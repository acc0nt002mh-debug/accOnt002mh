from __future__ import annotations

import io
import logging
import os
import stat
import subprocess
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.actors import Actor
from app.core.errors import DomainError
from app.core.ids import new_ulid
from app.ingestion import service as service_module
from app.ingestion.upload import is_read_only, set_read_only
from app.main import create_app
from app.projects.models import ProjectCreate


def _create_directory_link(link: Path, target: Path) -> bool:
    if os.name != "nt":
        try:
            link.symlink_to(target, target_is_directory=True)
            return True
        except OSError:
            return False
    escaped_link = str(link).replace("'", "''")
    escaped_target = str(target).replace("'", "''")
    command = (
        f"New-Item -ItemType Junction -Path '{escaped_link}' -Target '{escaped_target}' | Out-Null"
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        check=False,
    )
    return result.returncode == 0 and link.exists()


def _make_read_only(path: Path, contents: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(contents)
    set_read_only(path)
    assert is_read_only(path)


def test_cleanup_removes_read_only_owned_staging_and_leaves_sibling(
    tmp_path: Path, settings_factory: Any
) -> None:
    app = create_app(settings_factory(workspace_dir=tmp_path / "workspace"))
    with TestClient(app, base_url="http://127.0.0.1:8000"):
        project = app.state.project_service.create(ProjectCreate(name="Cleanup owner"), Actor())
        source_id = new_ulid()
        sibling_id = new_ulid()
        owned = app.state.workspace.staging_dir(project.id, source_id)
        sibling = app.state.workspace.staging_dir(project.id, sibling_id)
        _make_read_only(owned / "payload", b"sealed payload")
        _make_read_only(owned / "nested" / "complete.json", b"manifest")
        _make_read_only(sibling / "payload", b"another source")

        assert app.state.source_service._cleanup_staging(project.id, source_id) is True
        assert app.state.source_service._cleanup_staging(project.id, source_id) is True

        assert not owned.exists()
        assert sibling.is_dir()
        assert (sibling / "payload").read_bytes() == b"another source"


def test_cleanup_unlinks_reparse_point_without_touching_its_target(
    tmp_path: Path, settings_factory: Any
) -> None:
    app = create_app(settings_factory(workspace_dir=tmp_path / "workspace"))
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "keep.csv"
    sentinel.write_bytes(b"outside data")

    with TestClient(app, base_url="http://127.0.0.1:8000"):
        project = app.state.project_service.create(ProjectCreate(name="Cleanup link"), Actor())
        source_id = new_ulid()
        owned = app.state.workspace.staging_dir(project.id, source_id)
        _make_read_only(owned / "payload", b"staged")
        link = owned / "outside-link"
        if not _create_directory_link(link, outside):
            pytest.skip("The environment cannot create a directory symlink or junction.")

        assert app.state.source_service._cleanup_staging(project.id, source_id) is True

        assert not owned.exists()
        assert sentinel.read_bytes() == b"outside data"


@pytest.mark.skipif(os.name != "nt", reason="This race regression covers Windows junction cleanup.")
def test_cleanup_race_does_not_follow_replaced_directory_junction(
    tmp_path: Path,
    settings_factory: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = create_app(settings_factory(workspace_dir=tmp_path / "workspace"))
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "keep.csv"
    sentinel.write_bytes(b"outside data")

    with TestClient(app, base_url="http://127.0.0.1:8000"):
        project = app.state.project_service.create(ProjectCreate(name="Cleanup race"), Actor())
        source_id = new_ulid()
        owned = app.state.workspace.staging_dir(project.id, source_id)
        nested = owned / "nested"
        nested.mkdir(parents=True)
        (nested / "payload").write_bytes(b"staged payload")
        backup = owned / "nested-original"
        real_scandir = os.scandir
        swapped = False

        def replace_before_scan(path: str | os.PathLike[str]):
            nonlocal swapped
            if not swapped and Path(path).name == nested.name:
                os.rename(nested, backup)
                if not _create_directory_link(nested, outside):
                    os.rename(backup, nested)
                    pytest.skip("The environment cannot create a directory junction.")
                swapped = True
            return real_scandir(path)

        monkeypatch.setattr(service_module.os, "scandir", replace_before_scan)
        assert app.state.source_service._cleanup_staging(project.id, source_id) is False
        assert swapped
        assert sentinel.read_bytes() == b"outside data"

        monkeypatch.setattr(service_module.os, "scandir", real_scandir)
        if nested.exists():
            os.rmdir(nested)
        if backup.exists():
            os.rename(backup, nested)
        assert app.state.source_service._cleanup_staging(project.id, source_id) is True
        assert not owned.exists()
        assert sentinel.read_bytes() == b"outside data"


def test_cleanup_reports_failure_when_source_staging_remains(
    tmp_path: Path,
    settings_factory: Any,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sentinel = r"XADB_PRIVATE_SENTINEL_C:\Users\synthetic\secret.csv"
    app = create_app(settings_factory(workspace_dir=tmp_path / "workspace"))
    with TestClient(app, base_url="http://127.0.0.1:8000"):
        project = app.state.project_service.create(ProjectCreate(name="Cleanup failure"), Actor())
        source_id = new_ulid()
        stage_dir = app.state.workspace.staging_dir(project.id, source_id)
        payload = stage_dir / "payload"
        _make_read_only(payload, b"cannot remove")
        real_scandir = os.scandir
        stage_identity = (stage_dir.stat().st_dev, stage_dir.stat().st_ino)

        def fail_owned_scan(path: Any) -> Any:
            targeted = os.name == "nt" and Path(path) == stage_dir
            if os.name != "nt" and isinstance(path, int):
                parent = os.fstat(path)
                targeted = (parent.st_dev, parent.st_ino) == stage_identity
            if targeted:
                raise PermissionError(13, "XADB_PRIVATE_STAGING_MESSAGE", sentinel)
            return real_scandir(path)

        monkeypatch.setattr(service_module.os, "scandir", fail_owned_scan)
        with caplog.at_level(logging.ERROR, logger="xagenticdb"):
            assert app.state.source_service._cleanup_staging(project.id, source_id) is False

        assert payload.exists()
        assert payload.read_bytes() == b"cannot remove"
        assert "Could not clean source staging" in caplog.text
        assert "Source staging artifacts remain" in caplog.text
        assert "XADB_PRIVATE_STAGING_MESSAGE" not in caplog.text
        assert sentinel not in caplog.text
        assert all(sentinel not in record.getMessage() for record in caplog.records)
        captured_stderr = capsys.readouterr().err
        assert "XADB_PRIVATE_STAGING_MESSAGE" not in captured_stderr
        assert sentinel not in captured_stderr
        with app.state.database.connection() as connection:
            assert connection.execute("SELECT COUNT(*) FROM source_files").fetchone()[0] == 0


@pytest.mark.skipif(
    os.name != "posix", reason="This race regression covers POSIX artifact cleanup."
)
def test_final_artifact_cleanup_does_not_block_or_unlink_replaced_fifo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parent = tmp_path / "originals"
    parent.mkdir()
    artifact = parent / "payload.csv"
    artifact.write_bytes(b"synthetic artifact")
    parent_descriptor = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    real_open = os.open
    replaced = False

    def replace_with_fifo(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        nonlocal replaced
        if path == artifact.name and kwargs.get("dir_fd") == parent_descriptor and not replaced:
            artifact.unlink()
            os.mkfifo(artifact)
            replaced = True
        return real_open(path, flags, *args, **kwargs)

    try:
        monkeypatch.setattr(service_module.os, "open", replace_with_fifo)
        supported_dir_fd = set(os.supports_dir_fd)
        supported_dir_fd.add(replace_with_fifo)
        monkeypatch.setattr(service_module.os, "supports_dir_fd", supported_dir_fd)
        with pytest.raises(OSError, match="source artifact changed"):
            service_module._remove_staging_entry_at(
                parent_descriptor, artifact.name, file_only=True
            )
    finally:
        os.close(parent_descriptor)

    assert replaced
    assert artifact.exists()
    assert stat.S_ISFIFO(artifact.lstat().st_mode)


def test_interrupted_terminal_cleanup_removes_read_only_artifacts_and_keeps_original(
    tmp_path: Path, settings_factory: Any
) -> None:
    app = create_app(settings_factory(workspace_dir=tmp_path / "workspace"))
    with TestClient(app, base_url="http://127.0.0.1:8000"):
        project = app.state.project_service.create(ProjectCreate(name="Terminal cleanup"), Actor())
        stored = app.state.source_service.receive_upload(
            project.id, io.BytesIO(b"id,value\n1,kept\n"), "kept.csv"
        )
        with app.state.database.connection() as connection:
            stored_row = app.state.source_service.repository.get(connection, stored.id)
            assert stored_row is not None
            original_path = app.state.workspace.resolve_relative(stored_row["stored_rel_path"])
            original_bytes = original_path.read_bytes()
            stored_manifest = service_module._CompletedSource(
                version=1,
                source_id=stored.id,
                project_id=project.id,
                original_name=stored_row["original_name"],
                size_bytes=stored_row["size_bytes"],
                sha256=stored_row["sha256"],
                detected_format=stored_row["detected_format"],
                imported_via=stored_row["imported_via"],
                stored_rel_path=stored_row["stored_rel_path"],
            )

        failed_id = new_ulid()
        app.state.source_service._begin_receive(
            project.id, failed_id, "failed.csv", "upload", Actor()
        )
        app.state.source_service._mark_failed(project.id, failed_id, "IO_ERROR", Actor())
        stored_stage = app.state.workspace.staging_dir(project.id, stored.id)
        _make_read_only(stored_stage / "payload", b"stale payload")
        app.state.source_service._write_manifest(stored_stage, stored_manifest)
        failed_stage = app.state.workspace.staging_dir(project.id, failed_id)
        _make_read_only(failed_stage / "payload", b"stale payload")
        _make_read_only(failed_stage / "complete.json", b"corrupt manifest")

        app.state.source_service.recover_interrupted()

        assert not stored_stage.exists()
        assert failed_stage.is_dir()
        assert (failed_stage / "complete.json").read_bytes() == b"corrupt manifest"
        assert (failed_stage / "payload").read_bytes() == b"stale payload"
        assert original_path.read_bytes() == original_bytes


def test_failure_after_read_only_staging_cleans_only_its_source(
    tmp_path: Path, settings_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(settings_factory(workspace_dir=tmp_path / "workspace"))
    with TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False):
        project = app.state.project_service.create(ProjectCreate(name="Failure cleanup"), Actor())
        source_id = new_ulid()
        sibling_id = new_ulid()
        monkeypatch.setattr(app.state.source_service, "id_generator", lambda: source_id)
        sibling = app.state.workspace.staging_dir(project.id, sibling_id)
        _make_read_only(sibling / "payload", b"sibling")

        def fail_after_read_only(_stage_dir: Path, _manifest: Any, staged_path: Path) -> None:
            assert is_read_only(staged_path)
            raise OSError("simulated failure after read-only transition")

        monkeypatch.setattr(app.state.source_service, "_complete_manifest", fail_after_read_only)
        with pytest.raises(DomainError) as error:
            app.state.source_service.receive_upload(
                project.id, io.BytesIO(b"a,b\n1,2\n"), "failure.csv"
            )

        assert error.value.code == "INTERNAL_ERROR"
        assert not app.state.workspace.staging_dir(project.id, source_id).exists()
        assert sibling.is_dir()
        assert (sibling / "payload").read_bytes() == b"sibling"
