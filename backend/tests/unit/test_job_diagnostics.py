from __future__ import annotations

import csv
import sqlite3
import sys
from typing import Any, cast, get_args

import pytest

from app.jobs import diagnostics
from app.jobs.diagnostics import SafeFailureDetails, capture_failure, safe_phase
from app.jobs.models import JobErrorCategory, JobPhase
from app.jobs.worker import JobFailure


class OutOfMemoryError(Exception):
    pass


class _HostileIdentity:
    def __getattribute__(self, _name: str) -> Any:
        raise AssertionError("hostile identity attributes must not be accessed")

    def __hash__(self) -> int:
        raise AssertionError("hostile identity must not be hashed")

    def __str__(self) -> str:
        raise AssertionError("hostile identity must not be stringified")


class _TextSubclass(str):
    pass


def test_capture_failure_records_qualified_exception_without_message() -> None:
    secret_detail = "synthetic-header-value-must-not-be-logged"
    error = csv.Error(secret_detail)

    details = capture_failure(error, conversion=True)

    assert details.exception_type == "_csv.Error"
    assert details.error_category == "conversion"
    assert secret_detail not in repr(details)


def test_capture_failure_does_not_read_exception_payload_or_chaining() -> None:
    secrets = (
        "private-message",
        "private-argument",
        "private-note",
        "private-cause",
        "private-context",
    )

    class HostileError(Exception):
        def __str__(self) -> str:
            raise AssertionError("exception text must not be formatted")

    error = HostileError(secrets[0], secrets[1])
    error.add_note(secrets[2])
    error.__cause__ = ValueError(secrets[3])
    error.__context__ = RuntimeError(secrets[4])

    def hostile_getattribute(self: HostileError, name: str) -> Any:
        if name in {"message", "args", "__notes__", "__cause__", "__context__"}:
            raise AssertionError("exception payload must not be inspected")
        return super(HostileError, self).__getattribute__(name)

    type.__setattr__(HostileError, "__getattribute__", hostile_getattribute)

    details = capture_failure(error, conversion=True)

    assert details.exception_type.endswith(".HostileError")
    assert details.error_category == "conversion"
    assert all(secret not in repr(details) for secret in secrets)


def test_capture_failure_does_not_expose_oserror_filename() -> None:
    private_path = "synthetic-private-path.csv"
    error = OSError(5, "private message", private_path)

    details = capture_failure(error, conversion=False)

    assert details.error_category == "storage_io"
    assert private_path not in repr(details)
    assert "private message" not in repr(details)


def test_capture_failure_uses_safe_fallback_for_hostile_frame_identity() -> None:
    module_globals = globals()
    original_module_name = module_globals["__name__"]
    error: ValueError
    try:
        try:
            raise ValueError("synthetic")
        except ValueError as caught:
            error = caught
        module_globals["__name__"] = _HostileIdentity()

        details = capture_failure(error, conversion=True)
    finally:
        module_globals["__name__"] = original_module_name

    assert details.exception_type == "builtins.ValueError"
    assert details.stack_frames
    assert all(frame.startswith("application.") for frame in details.stack_frames)


def test_capture_failure_handles_hostile_metaclass_identity_access() -> None:
    class HostileMeta(type):
        def __getattribute__(cls, name: str) -> Any:
            if name in {"__module__", "__qualname__", "__name__"}:
                raise AssertionError("metaclass identity access must be bypassed")
            return super().__getattribute__(name)

    class HostileMetaError(Exception, metaclass=HostileMeta):
        pass

    details = capture_failure(HostileMetaError("synthetic"), conversion=True)

    assert details.exception_type.endswith(".HostileMetaError")


@pytest.mark.parametrize(
    ("identity_name", "identity_kind"),
    [
        ("__module__", "hostile_object"),
        ("__module__", "string_subclass"),
        ("__qualname__", "invalid_string"),
    ],
)
def test_capture_failure_rejects_malformed_exception_identity(
    identity_name: str, identity_kind: str
) -> None:
    identity_value: object
    if identity_kind == "hostile_object":
        identity_value = _HostileIdentity()
    elif identity_kind == "string_subclass":
        identity_value = _TextSubclass("synthetic.module")
    else:
        identity_value = "invalid/name"
    malformed_error_type = type("MalformedIdentityError", (Exception,), {})
    type.__setattr__(malformed_error_type, identity_name, identity_value)

    details = capture_failure(malformed_error_type("synthetic"), conversion=True)

    assert details.exception_type == "UnknownException"
    assert "invalid/name" not in repr(details)


def test_capture_failure_returns_constant_record_if_collection_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_collection(*_args: object, **_kwargs: object) -> tuple[str, ...]:
        raise KeyboardInterrupt

    monkeypatch.setattr(diagnostics, "_traceback_frames", fail_collection)

    details = capture_failure(ValueError("private"), conversion=True)

    assert details == diagnostics._SAFE_FAILURE_FALLBACK
    assert details.stack_frames == ("diagnostics_unavailable",)
    assert "private" not in repr(details)


@pytest.mark.parametrize(
    ("error", "conversion", "expected_category"),
    [
        (MemoryError(), True, "resource_limit"),
        (OutOfMemoryError(), True, "resource_limit"),
        (sqlite3.OperationalError("synthetic"), True, "database"),
        (OSError("synthetic"), True, "storage_io"),
        (ValueError("synthetic"), True, "conversion"),
        (ValueError("synthetic"), False, "worker_internal"),
    ],
)
def test_capture_failure_preserves_exception_category_matrix(
    error: BaseException, conversion: bool, expected_category: JobErrorCategory
) -> None:
    details = capture_failure(error, conversion=conversion)

    assert details.error_category == expected_category


@pytest.mark.parametrize("category", get_args(JobErrorCategory))
def test_job_failure_preserves_every_existing_error_category(
    category: JobErrorCategory,
) -> None:
    details = SafeFailureDetails(category, "synthetic.Error", ("traceback_unavailable",))

    assert JobFailure("SYNTHETIC_FAILURE", details=details).error_category == category


@pytest.mark.parametrize(
    ("code", "expected_category"),
    [
        ("INSUFFICIENT_DISK_SPACE", "resource_limit"),
        ("SOURCE_TOO_LARGE", "resource_limit"),
        ("STORAGE_UNAVAILABLE", "storage_io"),
        ("SOURCE_ARTIFACT_UNAVAILABLE", "storage_io"),
        ("SOURCE_INTEGRITY_MISMATCH", "integrity"),
        ("SOURCE_INTEGRITY_METADATA_MISSING", "integrity"),
        ("SOURCE_FORMAT_UNSUPPORTED", "input_format"),
        ("ARTIFACT_REGISTRATION_FAILED", "publication"),
        ("PARQUET_SCHEMA_UNSUPPORTED", "publication"),
        ("UNMAPPED_FAILURE", None),
    ],
)
def test_job_failure_preserves_existing_code_category_mapping(
    code: str, expected_category: JobErrorCategory | None
) -> None:
    assert JobFailure(code).error_category == expected_category


def _error_with_traceback_depth(depth: int) -> BaseException:
    error = RuntimeError("synthetic")

    def descend(remaining: int) -> None:
        if remaining == 0:
            raise error
        descend(remaining - 1)

    try:
        descend(depth - 2)
    except RuntimeError as caught:
        traceback_node = BaseException.__getattribute__(caught, "__traceback__")
        actual_depth = 0
        while traceback_node is not None:
            actual_depth += 1
            traceback_node = traceback_node.tb_next
        if actual_depth != depth:
            raise AssertionError("synthetic traceback depth was not constructed exactly") from None
        return caught
    raise AssertionError("synthetic error was not raised")


@pytest.mark.parametrize("depth", [63, 64, 65, 1000])
def test_capture_failure_respects_diagnostic_depth_boundary(depth: int) -> None:
    old_recursion_limit = sys.getrecursionlimit()
    try:
        if depth + 100 >= old_recursion_limit:
            sys.setrecursionlimit(depth + 200)
        error = _error_with_traceback_depth(depth)
    finally:
        sys.setrecursionlimit(old_recursion_limit)

    details = capture_failure(error, conversion=True)

    if depth <= 64:
        assert len(details.stack_frames) == depth
        assert not any(frame.startswith("stack_truncated:") for frame in details.stack_frames)
    else:
        assert details.stack_frames[0] == f"stack_truncated:{depth - 64}"
        assert len(details.stack_frames) == 65


@pytest.mark.parametrize("phase", get_args(JobPhase))
def test_safe_phase_returns_canonical_member_for_every_job_phase(phase: JobPhase) -> None:
    assert safe_phase(phase) is phase


@pytest.mark.parametrize(
    "value",
    [None, 1, [], {}],
)
def test_safe_phase_rejects_non_exact_strings_without_inspecting_them(value: object) -> None:
    assert safe_phase(value) is None


def test_safe_phase_rejects_hostile_and_string_subclass_values() -> None:
    assert safe_phase(_HostileIdentity()) is None
    assert safe_phase(_TextSubclass("csv_sniffing")) is None


def test_safe_phase_returns_none_for_unknown_exact_string() -> None:
    assert safe_phase("not_a_job_phase") is None


@pytest.mark.parametrize(
    "code",
    [
        "A",
        "CONVERSION_FAILED",
        "A" + "1" * 63,
    ],
)
def test_job_failure_accepts_codes_matching_existing_pattern(code: str) -> None:
    assert JobFailure(code).code == code


@pytest.mark.parametrize(
    "code",
    [
        "",
        "lowercase",
        "1STARTS_WITH_NUMBER",
        "HAS-HYPHEN",
        "A" * 65,
        None,
        _TextSubclass("SYNTHETIC_FAILURE"),
    ],
)
def test_job_failure_rejects_invalid_codes_at_construction(code: object) -> None:
    with pytest.raises(ValueError, match="^Job error code is invalid\\.$"):
        JobFailure(cast(str, code))


def test_diagnostic_failure_does_not_replace_original_job_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_failure = ValueError("private failure detail")

    def fail_collection(*_args: object, **_kwargs: object) -> tuple[str, ...]:
        raise RuntimeError("diagnostic subsystem failure")

    monkeypatch.setattr(diagnostics, "_traceback_frames", fail_collection)

    failure = JobFailure.from_exception(
        "CONVERSION_FAILED",
        original_failure,
        failure_stage="raw_text_writing",
    )

    assert failure.code == "CONVERSION_FAILED"
    assert failure.failure_stage == "raw_text_writing"
    assert failure.details == diagnostics._SAFE_FAILURE_FALLBACK
    assert "private failure detail" not in repr(failure.details)
    assert "diagnostic subsystem failure" not in repr(failure.details)
