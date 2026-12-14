from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.core.actors import Actor
from app.core.hashing import sha256_stream
from app.core.ids import new_ulid
from app.ingestion.service import _CompletedSource
from app.ingestion.sniff_magic import detect_source_format
from app.main import create_app
from app.projects.models import ProjectCreate


def test_recovery_promotes_a_sealed_staged_payload(tmp_path: Path, settings_factory: Any) -> None:
    app = create_app(settings_factory(workspace_dir=tmp_path / "workspace"))
    project_id: str
    source_id = new_ulid()
    body = b"a,b\n1,2\n"

    with TestClient(app, base_url="http://127.0.0.1:8000"):
        project = app.state.project_service.create(ProjectCreate(name="Staged recovery"), Actor())
        project_id = project.id
        app.state.source_service._begin_receive(
            project_id, source_id, "recovered.csv", "upload", Actor()
        )
        stage_dir = app.state.workspace.staging_dir(project_id, source_id)
        stage_dir.mkdir(parents=True)
        staged = stage_dir / "payload"
        staged.write_bytes(body)
        hashed = sha256_stream(io.BytesIO(body))
        manifest = _CompletedSource(
            version=1,
            source_id=source_id,
            project_id=project_id,
            original_name="recovered.csv",
            size_bytes=hashed.size_bytes,
            sha256=hashed.sha256,
            detected_format=detect_source_format("recovered.csv", staged),
            imported_via="upload",
            stored_rel_path=app.state.source_service.workspace.relative_path(
                app.state.source_service.workspace.originals_dir(project_id)
                / hashed.sha256[:2]
                / hashed.sha256
                / "recovered.csv"
            ),
        )
        app.state.source_service._complete_manifest(stage_dir, manifest, staged)

    recovered = create_app(app.state.settings)
    with TestClient(recovered, base_url="http://127.0.0.1:8000"):
        stored = recovered.state.source_service.get_for_project(project_id, source_id)
        assert stored.status == "stored"
        assert not recovered.state.workspace.staging_dir(project_id, source_id).exists()
        with recovered.state.database.connection() as connection:
            assert recovered.state.audit_service.verify_chain(connection).ok


def test_recovery_marks_manifest_with_missing_payload_and_final_file_failed(
    tmp_path: Path, settings_factory: Any
) -> None:
    app = create_app(settings_factory(workspace_dir=tmp_path / "workspace"))
    source_id = new_ulid()

    with TestClient(app, base_url="http://127.0.0.1:8000"):
        project = app.state.project_service.create(ProjectCreate(name="Missing recovery"), Actor())
        app.state.source_service._begin_receive(
            project.id, source_id, "missing.csv", "upload", Actor()
        )
        stage_dir = app.state.workspace.staging_dir(project.id, source_id)
        stage_dir.mkdir(parents=True)
        manifest = _CompletedSource(
            version=1,
            source_id=source_id,
            project_id=project.id,
            original_name="missing.csv",
            size_bytes=5,
            sha256="0" * 64,
            detected_format="csv",
            imported_via="upload",
            stored_rel_path=app.state.workspace.relative_path(
                app.state.workspace.originals_dir(project.id) / "00" / "missing.csv"
            ),
        )
        app.state.source_service._write_manifest(stage_dir, manifest)
        project_id = project.id

    recovered = create_app(app.state.settings)
    with TestClient(recovered, base_url="http://127.0.0.1:8000"):
        source = recovered.state.source_service.get_for_project(project.id, source_id)
        assert source.status == "failed"
        assert not recovered.state.workspace.staging_dir(project_id, source_id).exists()
