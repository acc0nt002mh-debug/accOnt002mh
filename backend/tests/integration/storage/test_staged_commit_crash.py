from __future__ import annotations

import errno
import os
from pathlib import Path

import pytest

from app.storage.commit import StagedCommit, StagedCommitFinalizationError


def test_staged_commit_atomically_moves_closed_file(tmp_path: Path) -> None:
    staging = tmp_path / "project" / "staging" / "source" / "payload"
    final = tmp_path / "project" / "originals" / "sha" / "name.csv"
    staging.parent.mkdir(parents=True)
    staging.write_bytes(b"source bytes")

    result = StagedCommit(staging).finalize(final)

    assert result == final
    assert final.read_bytes() == b"source bytes"
    assert not staging.exists()


def test_staged_commit_never_replaces_an_existing_final_file(tmp_path: Path) -> None:
    staging = tmp_path / "staging" / "payload"
    final = tmp_path / "final" / "name.csv"
    staging.parent.mkdir(parents=True)
    final.parent.mkdir(parents=True)
    staging.write_bytes(b"new source")
    final.write_bytes(b"committed original")

    with pytest.raises(FileExistsError):
        StagedCommit(staging).finalize(final)

    assert staging.read_bytes() == b"new source"
    assert final.read_bytes() == b"committed original"


def test_staged_commit_reports_failure_after_creating_the_final_hard_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    staging = tmp_path / "project" / "staging" / "payload"
    final = tmp_path / "project" / "originals" / "name.csv"
    staging.parent.mkdir(parents=True)
    staging.write_bytes(b"source bytes")

    def fail_after_link(_path: str | os.PathLike[str], _mode: int) -> None:
        raise PermissionError("simulated post-link finalization failure")

    monkeypatch.setattr("app.storage.commit.os.chmod", fail_after_link)

    with pytest.raises(StagedCommitFinalizationError) as error:
        StagedCommit(staging).finalize(final)

    assert error.value.final_path == final
    assert staging.read_bytes() == b"source bytes"
    assert final.read_bytes() == b"source bytes"


@pytest.mark.skipif(os.name != "nt", reason="Windows sharing violations use WinError codes.")
def test_staged_commit_retries_windows_sharing_violation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    staging = tmp_path / "staging" / "payload"
    final = tmp_path / "final" / "name.csv"
    staging.parent.mkdir(parents=True)
    staging.write_bytes(b"source bytes")
    link = os.link
    calls = 0

    def flaky_link(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
        nonlocal calls
        calls += 1
        if calls < 3:
            error = PermissionError("sharing violation")
            error.winerror = 32  # type: ignore[attr-defined]
            raise error
        link(source, target)

    monkeypatch.setattr("app.storage.commit.os.link", flaky_link)
    result = StagedCommit(staging, initial_delay_seconds=0).finalize(final)

    assert result == final
    assert calls == 3
    assert final.read_bytes() == b"source bytes"


def test_staged_commit_does_not_retry_non_sharing_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    staging = tmp_path / "staging" / "payload"
    final = tmp_path / "final" / "name.csv"
    staging.parent.mkdir(parents=True)
    staging.write_bytes(b"source bytes")
    calls = 0

    def fail_link(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
        nonlocal calls
        calls += 1
        raise OSError(errno.EIO, "I/O error")

    monkeypatch.setattr("app.storage.commit.os.link", fail_link)
    with pytest.raises(OSError):
        StagedCommit(staging, initial_delay_seconds=0).finalize(final)

    assert calls == 1
    assert staging.read_bytes() == b"source bytes"
    assert not final.exists()


def test_staged_commit_rejects_a_destination_that_appears_after_precheck(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    staging = tmp_path / "staging" / "payload"
    final = tmp_path / "final" / "name.csv"
    staging.parent.mkdir(parents=True)
    staging.write_bytes(b"staged")
    link = os.link

    def create_conflict_then_link(
        source: str | os.PathLike[str], target: str | os.PathLike[str]
    ) -> None:
        Path(target).write_bytes(b"existing")
        link(source, target)

    monkeypatch.setattr("app.storage.commit.os.link", create_conflict_then_link)
    with pytest.raises(FileExistsError):
        StagedCommit(staging, initial_delay_seconds=0).finalize(final)

    assert staging.read_bytes() == b"staged"
    assert final.read_bytes() == b"existing"
