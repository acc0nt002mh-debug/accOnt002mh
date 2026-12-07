from __future__ import annotations

import errno
import importlib
import os
import stat
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, cast

_LOCK_RETRY_SECONDS = 0.05


class FileLockTimeout(TimeoutError):
    """Raised when another local process holds an advisory file lock too long."""


def _is_reparse_point(metadata: os.stat_result) -> bool:
    attributes = getattr(metadata, "st_file_attributes", 0)
    reparse_attribute = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(attributes & reparse_attribute)


def _lock_windows(descriptor: int, deadline: float) -> None:
    msvcrt = cast(Any, importlib.import_module("msvcrt"))

    retryable = {
        errno.EACCES,
        errno.EDEADLK,
        getattr(errno, "EAGAIN", errno.EACCES),
        getattr(errno, "EWOULDBLOCK", errno.EACCES),
    }
    while True:
        try:
            os.lseek(descriptor, 0, os.SEEK_SET)
            msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
            return
        except OSError as error:
            if error.errno not in retryable:
                raise
            if time.monotonic() >= deadline:
                raise FileLockTimeout(
                    "Timed out waiting for a workspace coordination lock."
                ) from error
            time.sleep(_LOCK_RETRY_SECONDS)


def _unlock_windows(descriptor: int) -> None:
    msvcrt = cast(Any, importlib.import_module("msvcrt"))

    os.lseek(descriptor, 0, os.SEEK_SET)
    msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)


def _lock_posix(descriptor: int, deadline: float) -> None:
    fcntl = cast(Any, importlib.import_module("fcntl"))

    while True:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError as error:
            if time.monotonic() >= deadline:
                raise FileLockTimeout(
                    "Timed out waiting for a workspace coordination lock."
                ) from error
            time.sleep(_LOCK_RETRY_SECONDS)
        except InterruptedError:
            continue


def _unlock_posix(descriptor: int) -> None:
    fcntl = cast(Any, importlib.import_module("fcntl"))

    fcntl.flock(descriptor, fcntl.LOCK_UN)


@contextmanager
def advisory_file_lock(path: Path, *, timeout_seconds: float = 60.0) -> Iterator[None]:
    """Hold a local-filesystem process lock until the context exits or process dies.

    Locks are advisory and coordinate cooperating processes on local filesystems. They
    are not a distributed lock for network filesystems or multiple hosts.
    """

    if timeout_seconds <= 0:
        raise ValueError("The file-lock timeout must be positive.")
    path.parent.mkdir(parents=True, exist_ok=True)
    parent_metadata = path.parent.lstat()
    if not stat.S_ISDIR(parent_metadata.st_mode) or _is_reparse_point(parent_metadata):
        raise OSError("The workspace coordination directory must be a real directory.")

    try:
        path_metadata = path.lstat()
    except FileNotFoundError:
        path_metadata = None
    if path_metadata is not None and (
        not stat.S_ISREG(path_metadata.st_mode) or _is_reparse_point(path_metadata)
    ):
        raise OSError("The workspace coordination lock must be a regular file.")

    descriptor = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    acquired = False
    deadline = time.monotonic() + timeout_seconds
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise OSError("The workspace coordination lock must be a regular file.")
        if os.name == "nt":
            if metadata.st_size == 0:
                os.write(descriptor, b"\0")
            _lock_windows(descriptor, deadline)
            acquired = True
        elif os.name == "posix":
            _lock_posix(descriptor, deadline)
            acquired = True
        else:
            raise OSError("Cross-process workspace coordination is unsupported on this platform.")

        yield
    finally:
        try:
            if acquired:
                if os.name == "nt":
                    _unlock_windows(descriptor)
                elif os.name == "posix":
                    _unlock_posix(descriptor)
        finally:
            os.close(descriptor)
