from __future__ import annotations

import errno
import sys
import time
from collections.abc import Callable
from pathlib import Path
from types import TracebackType
from typing import BinaryIO, Literal

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl


class ProjectWriterLock:
    """Cross-process local-filesystem lock for Project artifact writers and GC."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._stream: BinaryIO | None = None

    def try_acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        stream = self.path.open("a+b")
        if self.path.stat().st_size == 0:
            stream.write(b"\0")
            stream.flush()
        stream.seek(0)
        try:
            if sys.platform == "win32":
                try:
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError as error:
                    if error.errno in {errno.EACCES, errno.EDEADLK, errno.EAGAIN} or getattr(
                        error, "winerror", None
                    ) in {32, 33}:
                        stream.close()
                        return False
                    raise
            else:
                try:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    stream.close()
                    return False
        except BaseException:
            stream.close()
            raise
        self._stream = stream
        return True

    def acquire_with_checkpoint(self, checkpoint: Callable[[], None]) -> None:
        while not self.try_acquire():
            checkpoint()
            time.sleep(0.05)
        checkpoint()

    def release(self) -> None:
        stream = self._stream
        self._stream = None
        if stream is None:
            return
        try:
            stream.seek(0)
            if sys.platform == "win32":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        finally:
            stream.close()

    def __enter__(self) -> ProjectWriterLock:
        if not self.try_acquire():
            raise BlockingIOError(errno.EWOULDBLOCK, "Project writer lock is held.")
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> Literal[False]:
        self.release()
        return False
