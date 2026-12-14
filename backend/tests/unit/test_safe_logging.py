from __future__ import annotations

import io
import logging
import sys
import threading
from typing import Any, cast

import pytest

from app.core.logging import (
    SafeExceptionFormatter,
    configure_logging,
    safe_exception_hooks,
)
from app.jobs import runner as runner_module
from app.jobs.service import JobService
from app.jobs.worker import JobWorker

_SENTINEL = r"XADB_PRIVATE_SENTINEL_C:\Users\synthetic\secret.csv"
_FORMAT = "%(levelname)s %(name)s %(message)s"


def _raised_info(error: BaseException) -> tuple[type[BaseException], BaseException, Any]:
    try:
        raise error
    except BaseException as captured:
        return type(captured), captured, captured.__traceback__


def _record(
    message: object,
    args: tuple[object, ...] | dict[str, object] | None = (),
    exc_info: object = None,
) -> logging.LogRecord:
    record = logging.LogRecord(
        "xagenticdb.test",
        logging.ERROR,
        "synthetic.py",
        12,
        message,
        args,
        exc_info,  # type: ignore[arg-type]
    )
    return record


def test_safe_formatter_preserves_ordinary_structured_message() -> None:
    formatter = SafeExceptionFormatter(_FORMAT)
    record = _record("job_id=%s stage=%s", ("job-synthetic", "raw_text_writing"))

    assert formatter.format(record) == (
        "ERROR xagenticdb.test job_id=job-synthetic stage=raw_text_writing"
    )


def test_safe_formatter_excludes_exception_text_path_notes_and_traceback_text() -> None:
    cause = ValueError(f"cause={_SENTINEL}")
    error = OSError(5, f"message={_SENTINEL}", _SENTINEL)
    error.add_note(f"note={_SENTINEL}")
    error.__cause__ = cause
    error.__context__ = RuntimeError(f"context={_SENTINEL}")
    record = _record("operation failed", exc_info=_raised_info(error))
    record.exc_text = f"raw traceback source line={_SENTINEL}"

    rendered = SafeExceptionFormatter(_FORMAT).format(record)

    assert "exception_type=builtins.OSError" in rendered
    assert "safe_stack_frames=" in rendered
    assert _SENTINEL not in rendered
    assert "cause=" not in rendered
    assert "context=" not in rendered
    assert "note=" not in rendered
    assert "raw traceback" not in rendered


def test_safe_formatter_never_calls_exception_str() -> None:
    class HostileStringError(Exception):
        def __str__(self) -> str:
            raise AssertionError(_SENTINEL)

    error = HostileStringError(_SENTINEL)
    rendered = SafeExceptionFormatter(_FORMAT).format(
        _record("hostile exception", exc_info=_raised_info(error))
    )

    assert "HostileStringError" in rendered
    assert _SENTINEL not in rendered


def test_safe_formatter_sanitizes_exception_objects_in_message_arguments() -> None:
    error = ValueError(_SENTINEL)
    rendered = SafeExceptionFormatter(_FORMAT).format(_record("caught %s", (error,)))

    assert "exception:builtins.ValueError" in rendered
    assert _SENTINEL not in rendered


def test_main_error_log_pattern_sanitizes_exception_arguments_in_configured_handlers(
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = logging.getLogger()
    application_logger = logging.getLogger("xagenticdb")
    previous_root_handlers = root.handlers[:]
    previous_root_level = root.level
    previous_logger_handlers = application_logger.handlers[:]
    previous_logger_level = application_logger.level
    previous_propagate = application_logger.propagate
    application_output = io.StringIO()
    application_handler = logging.StreamHandler(application_output)
    stderr_handler = logging.StreamHandler()
    sentinel_error = RuntimeError(r"XADB_EXCEPTION_ARG_SENTINEL_C:\Users\synthetic\private.csv")

    class HostileStringError(RuntimeError):
        def __init__(self) -> None:
            super().__init__("synthetic hostile exception")
            self.str_calls = 0

        def __str__(self) -> str:
            self.str_calls += 1
            raise AssertionError("hostile exception string conversion")

    hostile_error = HostileStringError()
    try:
        root.handlers = [application_handler, stderr_handler]
        root.setLevel(logging.INFO)
        application_logger.handlers = []
        application_logger.setLevel(logging.NOTSET)
        application_logger.propagate = True
        configure_logging()

        assert all(
            isinstance(handler.formatter, SafeExceptionFormatter) for handler in root.handlers
        )
        # This intentionally matches main.py: logging.getLogger("xagenticdb").error("%s", exc)
        application_logger.error("%s", sentinel_error)
        application_logger.error("%s", hostile_error)
        application_logger.info("request_id=%s status=%s", "request-synthetic", 200)

        formatted_output = application_output.getvalue()
        captured_stderr = capsys.readouterr().err
        all_output = formatted_output + captured_stderr
        assert "XADB_EXCEPTION_ARG_SENTINEL_C:" not in all_output
        assert "private.csv" not in all_output
        assert "hostile exception string conversion" not in all_output
        assert hostile_error.str_calls == 0
        assert "request_id=request-synthetic status=200" in formatted_output
        assert "request_id=request-synthetic status=200" in captured_stderr
        assert "<exception:builtins.RuntimeError>" in formatted_output
        assert "<exception:builtins.RuntimeError>" in captured_stderr
    finally:
        root.handlers = previous_root_handlers
        root.setLevel(previous_root_level)
        application_logger.handlers = previous_logger_handlers
        application_logger.setLevel(previous_logger_level)
        application_logger.propagate = previous_propagate


def test_malformed_exc_info_returns_constant_safe_fallback() -> None:
    formatter = SafeExceptionFormatter(_FORMAT)
    records = [
        _record(f"{_SENTINEL}", exc_info=(ValueError, "not an exception", None)),
        _record(f"{_SENTINEL}", exc_info=(ValueError, ValueError(_SENTINEL))),
        _record(f"{_SENTINEL}", exc_info=(ValueError, ValueError(_SENTINEL), object())),
        _record(f"{_SENTINEL}", exc_info=(KeyError, ValueError(_SENTINEL), None)),
    ]

    assert all(
        formatter.format(record) == "logging record omitted because safe formatting failed"
        for record in records
    )
    assert all(_SENTINEL not in formatter.format(record) for record in records)


def test_sys_exception_hook_sanitizes_and_restores_without_stderr_leak(
    caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    caplog.set_level(logging.CRITICAL, logger="xagenticdb.exception")
    old_hook = sys.excepthook
    error = RuntimeError(_SENTINEL)

    with safe_exception_hooks():
        installed = sys.excepthook
        sys.excepthook(type(error), error, error.__traceback__)
        assert sys.excepthook is installed
        sys.excepthook(SystemExit, SystemExit(_SENTINEL), None)

    assert sys.excepthook is old_hook
    assert _SENTINEL not in caplog.text
    assert _SENTINEL not in capsys.readouterr().err
    assert sum("Uncaught exception" in record.getMessage() for record in caplog.records) == 1


def test_thread_exception_hook_sanitizes_without_recursive_logging_or_stderr_leak(
    caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    caplog.set_level(logging.CRITICAL, logger="xagenticdb.exception")
    old_hook = threading.excepthook

    def fail_in_thread() -> None:
        raise OSError(5, _SENTINEL, _SENTINEL)

    with safe_exception_hooks():
        installed = threading.excepthook
        thread = threading.Thread(target=fail_in_thread, name="synthetic-failing-thread")
        thread.start()
        thread.join()
        assert threading.excepthook is installed

    assert threading.excepthook is old_hook
    assert _SENTINEL not in caplog.text
    assert _SENTINEL not in capsys.readouterr().err
    assert sum("Uncaught exception" in record.getMessage() for record in caplog.records) == 1


def test_run_forever_fails_fast_without_raw_exception_and_preserves_control_exceptions(
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worker = JobWorker(
        cast(JobService, object()),
        {},
        worker_id="worker-synthetic",
        poll_seconds=0.01,
    )

    def fail_iteration() -> bool:
        raise RuntimeError(_SENTINEL)

    monkeypatch.setattr(worker, "run_once", fail_iteration)
    caplog.set_level(logging.ERROR, logger="xagenticdb.jobs")
    with pytest.raises(SystemExit) as failed:
        worker.run_forever(stop=threading.Event())
    assert failed.value.code == 1
    assert "exception_type=builtins.RuntimeError" in caplog.text
    assert _SENTINEL not in caplog.text

    def interrupt() -> bool:
        raise KeyboardInterrupt

    monkeypatch.setattr(worker, "run_once", interrupt)
    with pytest.raises(KeyboardInterrupt):
        worker.run_forever(stop=threading.Event())

    def exit_normally() -> bool:
        raise SystemExit(7)

    monkeypatch.setattr(worker, "run_once", exit_normally)
    with pytest.raises(SystemExit) as exited:
        worker.run_forever(stop=threading.Event())
    assert exited.value.code == 7

    def exit_with_message() -> bool:
        raise SystemExit(_SENTINEL)

    monkeypatch.setattr(worker, "run_once", exit_with_message)
    with pytest.raises(SystemExit) as sanitized_exit:
        worker.run_forever(stop=threading.Event())
    assert sanitized_exit.value.code == 1
    assert _SENTINEL not in caplog.text


def test_runner_logs_escaped_failures_safely_and_restores_hooks(
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old_sys_hook = sys.excepthook
    old_thread_hook = threading.excepthook
    caplog.set_level(logging.CRITICAL, logger="xagenticdb.jobs")

    def fail_startup(_settings: object = None) -> None:
        raise RuntimeError(_SENTINEL)

    monkeypatch.setattr(runner_module, "_run_worker", fail_startup)
    with pytest.raises(SystemExit) as failure:
        runner_module.run_worker()

    assert failure.value.code == 1
    assert "exception_type=builtins.RuntimeError" in caplog.text
    assert _SENTINEL not in caplog.text
    assert _SENTINEL not in capsys.readouterr().err
    assert sys.excepthook is old_sys_hook
    assert threading.excepthook is old_thread_hook

    def interrupt_startup(_settings: object = None) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(runner_module, "_run_worker", interrupt_startup)
    with pytest.raises(SystemExit) as interrupted:
        runner_module.run_worker()
    assert interrupted.value.code == 130
