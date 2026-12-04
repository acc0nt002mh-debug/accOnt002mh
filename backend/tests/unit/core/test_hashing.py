from __future__ import annotations

import hashlib
import io

import pytest

from app.core.hashing import (
    PayloadTooLargeError,
    StreamingHasher,
    copy_and_hash,
    sha256_stream,
)


def test_sha256_stream_matches_independent_digest_for_empty_and_small_inputs() -> None:
    for content in (b"", b"xadb source intake\n\x00\xff"):
        result = sha256_stream(io.BytesIO(content), chunk_size=3)
        assert result.sha256 == hashlib.sha256(content).hexdigest()
        assert result.size_bytes == len(content)


def test_copy_and_hash_reads_bounded_chunks_and_copies_all_bytes() -> None:
    class BoundedReader(io.BytesIO):
        def read(self, size: int = -1) -> bytes:
            assert 0 < size <= 4096
            return super().read(size)

    content = (b"xadb-phase1b-" * 32_000) + b"tail"
    destination = io.BytesIO()
    result = copy_and_hash(BoundedReader(content), destination, chunk_size=4096)
    assert destination.getvalue() == content
    assert result.sha256 == hashlib.sha256(content).hexdigest()
    assert result.size_bytes == len(content)


def test_streaming_hasher_rejects_bytes_over_limit_without_counting_them() -> None:
    hasher = StreamingHasher(max_bytes=3)
    hasher.update(b"ab")
    with pytest.raises(PayloadTooLargeError):
        hasher.update(b"cd")
    assert hasher.size_bytes == 2
    assert hasher.result().sha256 == hashlib.sha256(b"ab").hexdigest()


def test_sha256_stream_enforces_limit_and_chunk_size() -> None:
    with pytest.raises(PayloadTooLargeError):
        sha256_stream(io.BytesIO(b"four"), chunk_size=2, max_bytes=3)
    with pytest.raises(ValueError):
        sha256_stream(io.BytesIO(b"x"), chunk_size=0)
