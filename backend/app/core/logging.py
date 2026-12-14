from __future__ import annotations

import copy
import logging
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from types import TracebackType
from typing import Any, cast

_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"
_SAFE_FORMAT_FALLBACK = "logging record omitted because safe formatting failed"
_SAFE_HOOK_FALLBACK = "uncaught exception could not be safely recorded"
_HOOK_LOGGER = logging.getLogger("xagenticdb.exception")
_HOOK_STATE = threading.local()


def _is_exception(value: object) -> bool:
    try:
        return isinstance(value, BaseException)
    except BaseException:
        return False


def _is_system_exit(value: object) -> bool:
    try:
        value_type = type(value)
        mro = type.__getattribute__(value_type, "__mro__")
        return type(mro) is tuple and any(base is SystemExit for base in mro)
    except BaseException:
        return False


def _is_exception_type(value: object) -> bool:
    try:
        mro = type.__getattribute__(value, "__mro__")
        return type(mro) is tuple and any(base is BaseException for base in mro)
    except BaseException:
        return False


def _capture_safe_failure(error: BaseException) -> Any:
    # Keep core.logging independent at import time and use the established N2 policy.
    from app.jobs.diagnostics import capture_failure

    return capture_failure(error, conversion=False)


def _safe_exception_label(error: BaseException) -> str:
    try:
        label = _capture_safe_failure(error).exception_type
        return label if type(label) is str else "UnknownException"
    except BaseException:
        return "UnknownException"


def _safe_log_argument(value: object, *, depth: int = 0) -> object:
    if _is_exception(value):
        return f"<exception:{_safe_exception_label(cast(BaseException, value))}>"
    if depth >= 12:
        return "<nested log argument omitted>"
    if type(value) is tuple:
        return tuple(_safe_log_argument(item, depth=depth + 1) for item in value)
    if type(value) is list:
        return [_safe_log_argument(item, depth=depth + 1) for item in value]
    if type(value) is dict:
        return {
            _safe_log_argument(key, depth=depth + 1): _safe_log_argument(item, depth=depth + 1)
            for key, item in value.items()
        }
    return value


class SafeExceptionFormatter(logging.Formatter):
    """Render ordinary records normally and exception records without raw traceback data."""

    def format(self, record: logging.LogRecord) -> str:
        try:
            safe_record = copy.copy(record)
            failure = None
            exception_info = safe_record.exc_info
            if exception_info is not None:
                if (
                    type(exception_info) is not tuple
                    or len(exception_info) != 3
                    or not _is_exception(exception_info[1])
                    or not _is_exception_type(exception_info[0])
                    or exception_info[0] is not type(exception_info[1])
                    or (
                        exception_info[2] is not None
                        and not isinstance(exception_info[2], TracebackType)
                    )
                ):
                    return _SAFE_FORMAT_FALLBACK
                failure = _capture_safe_failure(exception_info[1])
            safe_record.exc_info = None
            # exc_text can be cached by a different formatter; never reuse it.
            safe_record.exc_text = None
            if _is_exception(safe_record.msg):
                safe_record.msg = (
                    f"<exception:{_safe_exception_label(cast(BaseException, safe_record.msg))}>"
                )
            safe_record.args = cast(Any, _safe_log_argument(safe_record.args))
            rendered = super().format(safe_record)
            if failure is None:
                return rendered
            return (
                f"{rendered} exception_type={failure.exception_type} "
                f"error_category={failure.error_category} "
                f"safe_stack_frames={failure.stack_frames}"
            )
        except BaseException:
            return _SAFE_FORMAT_FALLBACK


def _write_hook_fallback() -> None:
    try:
        sys.stderr.write(f"{_SAFE_HOOK_FALLBACK}\n")
        sys.stderr.flush()
    except BaseException:
        pass


def _record_uncaught_exception(error: BaseException) -> None:
    if getattr(_HOOK_STATE, "active", False):
        _write_hook_fallback()
        return
    _HOOK_STATE.active = True
    try:
        failure = _capture_safe_failure(error)
        _HOOK_LOGGER.critical(
            "Uncaught exception exception_type=%s error_category=%s safe_stack_frames=%s",
            failure.exception_type,
            failure.error_category,
            failure.stack_frames,
        )
    except BaseException:
        _write_hook_fallback()
    finally:
        _HOOK_STATE.active = False


@contextmanager
def safe_exception_hooks() -> Iterator[None]:
    """Install safe process/thread hooks for a bounded worker lifecycle."""
    previous_sys_hook = sys.excepthook
    previous_thread_hook = threading.excepthook

    def safe_sys_hook(
        _exception_type: type[BaseException],
        error: BaseException,
        _traceback: TracebackType | None,
    ) -> None:
        if _is_system_exit(error):
            return
        if _is_exception(error):
            _record_uncaught_exception(error)
        else:
            _write_hook_fallback()

    def safe_thread_hook(args: threading.ExceptHookArgs) -> None:
        try:
            error = args.exc_value
        except BaseException:
            _write_hook_fallback()
            return
        if _is_system_exit(error):
            return
        if _is_exception(error):
            _record_uncaught_exception(cast(BaseException, error))
        else:
            _write_hook_fallback()

    sys.excepthook = safe_sys_hook
    try:
        threading.excepthook = safe_thread_hook
    except BaseException:
        if sys.excepthook is safe_sys_hook:
            sys.excepthook = previous_sys_hook
        raise
    try:
        yield
    finally:
        if sys.excepthook is safe_sys_hook:
            sys.excepthook = previous_sys_hook
        if threading.excepthook is safe_thread_hook:
            threading.excepthook = previous_thread_hook


def configure_logging() -> None:
    logging.basicConfig(level=logging.INFO, format=_LOG_FORMAT)
    root = logging.getLogger()
    if not root.handlers:
        stream_handler = logging.StreamHandler()
        root.addHandler(stream_handler)
    for root_handler in root.handlers:
        root_handler.setFormatter(SafeExceptionFormatter(_LOG_FORMAT))


def log_internal_exception(request_id: str, error: Exception) -> None:
    # Keep this legacy API sink intentionally message-free.
    safe_label = _safe_exception_label(error)
    logging.getLogger("xagenticdb").error(
        "Unhandled API exception request_id=%s exception_type=%s",
        request_id,
        safe_label,
    )
