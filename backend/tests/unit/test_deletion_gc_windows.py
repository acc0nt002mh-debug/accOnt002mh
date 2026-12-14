from __future__ import annotations

import ctypes
import multiprocessing
import os
import stat
import subprocess
from pathlib import Path
from typing import Any

import pytest

from app.core.ids import new_ulid
from app.deletion import gc
from app.deletion.gc import safe_artifact_path, unlink_artifact_file
from app.storage.locks import ProjectWriterLock
from app.storage.workspace import Workspace


def _try_lock_in_child(path: str, result: Any) -> None:
    lock = ProjectWriterLock(Path(path))
    acquired = lock.try_acquire()
    result.put(acquired)
    if acquired:
        lock.release()


def _make_windows_artifact(tmp_path: Path) -> tuple[Workspace, str, Path, str]:
    workspace = Workspace(tmp_path / "workspace")
    workspace.ensure_layout()
    project_id = new_ulid()
    artifact_id = new_ulid()
    path = workspace.artifacts_dir(project_id, "typed_parquet", artifact_id) / "data.parquet"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"synthetic parquet placeholder")
    return workspace, project_id, path, workspace.relative_path(path)


def _create_junction(link: Path, target: Path) -> None:
    result = subprocess.run(
        ["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.skip("The Windows host could not create a synthetic directory junction.")


@pytest.mark.skipif(os.name != "nt", reason="Windows reparse-point behavior requires Windows")
@pytest.mark.parametrize("junction_component", ["typed_parquet", "artifact"])
def test_windows_rejects_junction_in_artifact_path(tmp_path: Path, junction_component: str) -> None:
    workspace = Workspace(tmp_path / "workspace")
    workspace.ensure_layout()
    project_id = new_ulid()
    artifact_id = new_ulid()
    project_artifacts = workspace.project_dir(project_id) / "artifacts"
    project_artifacts.mkdir(parents=True)
    external = tmp_path / "external"
    target = external / "typed_parquet" if junction_component == "typed_parquet" else external
    external_artifact = target / artifact_id
    external_artifact.mkdir(parents=True)
    outside_file = external_artifact / "data.parquet"
    outside_file.write_bytes(b"must remain outside the workspace")

    junction = project_artifacts / "typed_parquet"
    if junction_component == "artifact":
        junction.mkdir()
        junction = junction / artifact_id
    _create_junction(
        junction, target if junction_component == "typed_parquet" else external_artifact
    )
    relative_path = f"projects/{project_id}/artifacts/typed_parquet/{artifact_id}/data.parquet"
    try:
        with pytest.raises(ValueError, match="reparse point"):
            safe_artifact_path(workspace, project_id, relative_path)
        with pytest.raises(ValueError, match="reparse point"):
            unlink_artifact_file(workspace, project_id, relative_path)
        assert outside_file.read_bytes() == b"must remain outside the workspace"
    finally:
        junction.rmdir()


@pytest.mark.skipif(os.name != "nt", reason="Windows path-handle behavior requires Windows")
def test_windows_pinned_handles_block_ancestor_and_target_path_substitution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace, project_id, path, relative_path = _make_windows_artifact(tmp_path)
    moved_directory = path.parent.parent.with_name("typed_parquet_moved")
    replacement = path.with_name("replacement.parquet")
    replacement.write_bytes(b"replacement must remain")
    real_mark = gc._windows_mark_handle_for_deletion
    rename_errors: list[OSError] = []
    replace_errors: list[OSError] = []

    def attempt_substitution(kernel32: Any, handle: Any, wintypes: Any) -> None:
        try:
            os.rename(path.parent.parent, moved_directory)
        except OSError as error:
            rename_errors.append(error)
        try:
            os.replace(replacement, path)
        except OSError as error:
            replace_errors.append(error)
        real_mark(kernel32, handle, wintypes)

    monkeypatch.setattr(gc, "_windows_mark_handle_for_deletion", attempt_substitution)
    unlink_artifact_file(workspace, project_id, relative_path)

    assert rename_errors and getattr(rename_errors[0], "winerror", None) in {5, 32, 33}
    assert replace_errors and getattr(replace_errors[0], "winerror", None) in {5, 32, 33}
    assert not path.exists()
    assert replacement.read_bytes() == b"replacement must remain"


@pytest.mark.skipif(os.name != "nt", reason="Windows sharing modes require Windows")
def test_windows_open_handle_without_delete_sharing_is_retryable(
    tmp_path: Path,
) -> None:
    workspace, project_id, path, relative_path = _make_windows_artifact(tmp_path)
    kernel32, wintypes = gc._windows_api()
    kernel32.CreateFileW.argtypes = (
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    )
    kernel32.CreateFileW.restype = wintypes.HANDLE
    access_read = 0x80000000
    share_read_write = 0x00000001 | 0x00000002
    handle = kernel32.CreateFileW(
        gc._windows_path(path), access_read, share_read_write, None, 3, 0x80, None
    )
    invalid_handle = ctypes.c_void_p(-1).value
    assert handle is not None and int(handle) != invalid_handle
    try:
        with pytest.raises(OSError) as captured:
            unlink_artifact_file(workspace, project_id, relative_path)
        assert getattr(captured.value, "winerror", None) in {5, 32, 33}
        assert path.exists()
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(handle))


@pytest.mark.skipif(os.name != "nt", reason="Windows read-only attributes require Windows")
def test_windows_handle_deleter_removes_read_only_artifact(tmp_path: Path) -> None:
    workspace, project_id, path, relative_path = _make_windows_artifact(tmp_path)
    path.chmod(stat.S_IREAD)

    unlink_artifact_file(workspace, project_id, relative_path)

    assert not path.exists()


@pytest.mark.skipif(os.name != "posix", reason="POSIX no-follow symlink behavior requires POSIX CI")
def test_posix_handle_deleter_rejects_artifact_symlink_escape(tmp_path: Path) -> None:
    workspace = Workspace(tmp_path / "workspace")
    workspace.ensure_layout()
    project_id = new_ulid()
    artifact_id = new_ulid()
    outside = tmp_path / "outside"
    outside.mkdir()
    outside_file = outside / "data.parquet"
    outside_file.write_bytes(b"outside file must survive")
    artifacts = workspace.project_dir(project_id) / "artifacts"
    artifacts.mkdir(parents=True)
    (artifacts / "typed_parquet").symlink_to(outside, target_is_directory=True)
    relative_path = f"projects/{project_id}/artifacts/typed_parquet/{artifact_id}/data.parquet"

    with pytest.raises(ValueError, match="reparse point"):
        unlink_artifact_file(workspace, project_id, relative_path)

    assert outside_file.read_bytes() == b"outside file must survive"


def test_handle_deleter_retains_pending_artifact_when_integrity_metadata_mismatches(
    tmp_path: Path,
) -> None:
    workspace, project_id, path, relative_path = _make_windows_artifact(tmp_path)

    with pytest.raises(ValueError, match="does not match its pending metadata"):
        unlink_artifact_file(
            workspace,
            project_id,
            relative_path,
            expected_size_bytes=path.stat().st_size + 1,
            expected_sha256="0" * 64,
        )

    assert path.is_file()


def test_project_writer_lock_contends_across_processes(tmp_path: Path) -> None:
    path = tmp_path / "locks" / "project.lock"
    parent_lock = ProjectWriterLock(path)
    assert parent_lock.try_acquire()
    context = multiprocessing.get_context("spawn")
    result: Any = context.Queue()
    child = context.Process(target=_try_lock_in_child, args=(str(path), result))
    try:
        child.start()
        assert result.get(timeout=10) is False
        child.join(timeout=10)
        assert child.exitcode == 0
    finally:
        parent_lock.release()
        if child.is_alive():
            child.terminate()
            child.join(timeout=5)
