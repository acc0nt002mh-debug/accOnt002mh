from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import BinaryIO

from app.core.hashing import HashResult, copy_and_hash


def copy_stream_to_staging(
    source: BinaryIO,
    staged_path: Path,
    *,
    max_bytes: int,
) -> HashResult:
    staged_path.parent.mkdir(parents=True, exist_ok=True)
    with staged_path.open("xb") as destination:
        result = copy_and_hash(source, destination, max_bytes=max_bytes)
        destination.flush()
        os.fsync(destination.fileno())
    return result


def set_read_only(path: Path) -> None:
    os.chmod(path, stat.S_IREAD)


def is_read_only(path: Path) -> bool:
    return not bool(path.stat().st_mode & stat.S_IWRITE)
