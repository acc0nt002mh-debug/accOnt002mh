from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import BinaryIO

DEFAULT_CHUNK_SIZE = 1024 * 1024


@dataclass(frozen=True, slots=True)
class HashResult:
    sha256: str
    size_bytes: int


class PayloadTooLargeError(ValueError):
    pass


class StreamingHasher:
    def __init__(self, *, max_bytes: int | None = None) -> None:
        if max_bytes is not None and (type(max_bytes) is not int or max_bytes < 0):
            raise ValueError("max_bytes must be a non-negative integer.")
        self._digest = hashlib.sha256()
        self._size_bytes = 0
        self._max_bytes = max_bytes

    @property
    def size_bytes(self) -> int:
        return self._size_bytes

    def update(self, chunk: bytes) -> None:
        if not isinstance(chunk, bytes):
            raise TypeError("StreamingHasher accepts bytes only.")
        next_size = self._size_bytes + len(chunk)
        if self._max_bytes is not None and next_size > self._max_bytes:
            raise PayloadTooLargeError("The stream exceeds the configured byte limit.")
        self._digest.update(chunk)
        self._size_bytes = next_size

    def result(self) -> HashResult:
        return HashResult(sha256=self._digest.hexdigest(), size_bytes=self._size_bytes)


def _validate_chunk_size(chunk_size: int) -> None:
    if type(chunk_size) is not int or chunk_size <= 0:
        raise ValueError("chunk_size must be a positive integer.")


def sha256_stream(
    source: BinaryIO,
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    max_bytes: int | None = None,
) -> HashResult:
    _validate_chunk_size(chunk_size)
    hasher = StreamingHasher(max_bytes=max_bytes)
    while True:
        chunk = source.read(chunk_size)
        if not isinstance(chunk, bytes):
            raise TypeError("Binary streams must return bytes.")
        if not chunk:
            return hasher.result()
        hasher.update(chunk)


def copy_and_hash(
    source: BinaryIO,
    destination: BinaryIO,
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    max_bytes: int | None = None,
) -> HashResult:
    _validate_chunk_size(chunk_size)
    hasher = StreamingHasher(max_bytes=max_bytes)
    while True:
        chunk = source.read(chunk_size)
        if not isinstance(chunk, bytes):
            raise TypeError("Binary streams must return bytes.")
        if not chunk:
            return hasher.result()
        hasher.update(chunk)
        written = destination.write(chunk)
        if written != len(chunk):
            raise OSError("The destination did not accept the complete stream chunk.")
