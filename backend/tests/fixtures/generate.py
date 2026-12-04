from __future__ import annotations

import hashlib
from pathlib import Path


def write_generated_file(path: Path, size_bytes: int, *, chunk_size: int = 256 * 1024) -> str:
    """Write deterministic CSV bytes without materializing the whole file in memory."""
    if size_bytes < 0 or chunk_size <= 0:
        raise ValueError("size_bytes must be non-negative and chunk_size must be positive")
    path.parent.mkdir(parents=True, exist_ok=True)
    chunk = b"column_a,column_b\n123456789,987654321\n"
    digest = hashlib.sha256()
    remaining = size_bytes
    with path.open("wb") as destination:
        while remaining:
            part = chunk[: min(len(chunk), chunk_size, remaining)]
            destination.write(part)
            digest.update(part)
            remaining -= len(part)
    return digest.hexdigest()
