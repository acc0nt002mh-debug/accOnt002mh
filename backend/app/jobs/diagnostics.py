from __future__ import annotations

import re
import sqlite3
from collections import deque
from dataclasses import dataclass
from types import TracebackType
from typing import cast, get_args

from app.jobs.models import JobErrorCategory, JobPhase

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_.<>-]{0,127}$")
_EXCEPTION_IDENTITY = re.compile(r"^[A-Za-z_][A-Za-z0-9_.<>-]{0,255}$")
_PHASE_VALUES = cast(tuple[JobPhase, ...], get_args(JobPhase))
_PHASE_LOOKUP: dict[str, JobPhase] = {phase: phase for phase in _PHASE_VALUES}
_MAX_STACK_FRAMES = 64


@dataclass(frozen=True, slots=True)
class SafeFailureDetails:
    error_category: JobErrorCategory
    exception_type: str
    stack_frames: tuple[str, ...]


_SAFE_FAILURE_FALLBACK = SafeFailureDetails(
    error_category="worker_internal",
    exception_type="UnknownException",
    stack_frames=("diagnostics_unavailable",),
)


def capture_failure(error: BaseException, *, conversion: bool) -> SafeFailureDetails:
    """Capture allowlisted stack locations without allowing diagnostics to raise."""
    try:
        return _capture_failure(error, conversion=conversion)
    except BaseException:
        return _SAFE_FAILURE_FALLBACK


def _capture_failure(error: BaseException, *, conversion: bool) -> SafeFailureDetails:
    if type(conversion) is not bool:
        raise TypeError("conversion must be a bool")

    error_type = type(error)
    error_mro = type.__getattribute__(error_type, "__mro__")
    if type(error_mro) is not tuple:
        raise TypeError("exception MRO is unavailable")

    module = type.__getattribute__(error_type, "__module__")
    qualified_name = type.__getattribute__(error_type, "__qualname__")
    simple_name = type.__getattribute__(error_type, "__name__")
    exception_type = _safe_exception_identity(module, qualified_name)
    category = _error_category(error_mro, simple_name, conversion)
    frames = _traceback_frames(error, error_mro)
    return SafeFailureDetails(
        error_category=category,
        exception_type=exception_type,
        stack_frames=frames,
    )


def _safe_exception_identity(module: object, qualified_name: object) -> str:
    if type(module) is not str or type(qualified_name) is not str:
        return "UnknownException"
    if len(module) > 128 or len(qualified_name) > 128:
        return "UnknownException"
    identity = f"{module}.{qualified_name}"
    if _EXCEPTION_IDENTITY.fullmatch(identity) is None:
        return "UnknownException"
    return identity


def _error_category(
    error_mro: tuple[object, ...], simple_name: object, conversion: bool
) -> JobErrorCategory:
    is_memory_error = any(base is MemoryError for base in error_mro)
    is_named_out_of_memory = type(simple_name) is str and simple_name in {
        "OutOfMemoryException",
        "OutOfMemoryError",
    }
    if is_memory_error or is_named_out_of_memory:
        return "resource_limit"
    if any(base is sqlite3.Error for base in error_mro):
        return "database"
    if any(base is OSError for base in error_mro):
        return "storage_io"
    if conversion:
        return "conversion"
    return "worker_internal"


def _safe_identifier(value: object, fallback: str) -> str:
    if type(value) is not str or _IDENTIFIER.fullmatch(value) is None:
        return fallback
    return value


def _traceback_frames(error: BaseException, error_mro: tuple[object, ...]) -> tuple[str, ...]:
    if not any(base is BaseException for base in error_mro):
        return ("traceback_unavailable",)

    traceback_node = cast(
        TracebackType | None,
        BaseException.__getattribute__(error, "__traceback__"),
    )
    if traceback_node is None:
        return ("traceback_unavailable",)

    frames: deque[str] = deque(maxlen=_MAX_STACK_FRAMES)
    frame_count = 0
    while traceback_node is not None:
        frame = traceback_node.tb_frame
        module = _safe_identifier(frame.f_globals.get("__name__", "application"), "application")
        function = _safe_identifier(frame.f_code.co_name, "callable")
        line_number = traceback_node.tb_lineno
        if type(line_number) is not int or line_number < 0:
            line_number = 0
        frames.append(f"{module}.{function}:{line_number}")
        frame_count += 1
        traceback_node = traceback_node.tb_next

    if frame_count > _MAX_STACK_FRAMES:
        return (f"stack_truncated:{frame_count - _MAX_STACK_FRAMES}", *frames)
    return tuple(frames) if frames else ("traceback_unavailable",)


def safe_phase(value: object) -> JobPhase | None:
    """Return the canonical allowlisted phase for an exact string, else None."""
    if type(value) is not str:
        return None
    return _PHASE_LOOKUP.get(value)
