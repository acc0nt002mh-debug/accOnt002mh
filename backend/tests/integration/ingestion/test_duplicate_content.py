from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.core.actors import Actor
from app.main import create_app
from app.projects.models import ProjectCreate


def test_duplicate_content_reuses_original_path_without_rewriting_existing_source(
    tmp_path: Path, settings_factory: Any
) -> None:
    body = b"id,name\n1,alpha\n"
    app = create_app(settings_factory(workspace_dir=tmp_path / "workspace"))
    with TestClient(app, base_url="http://127.0.0.1:8000"):
        project = app.state.project_service.create(ProjectCreate(name="Duplicate test"), Actor())
        first = app.state.source_service.receive_upload(project.id, io.BytesIO(body), "first.csv")
        with app.state.database.connection() as connection:
            first_row = connection.execute(
                "SELECT * FROM source_files WHERE id = ?", (first.id,)
            ).fetchone()
            assert first_row is not None
            original_path = app.state.workspace.resolve_relative(first_row["stored_rel_path"])
            original_before = original_path.read_bytes()
        second = app.state.source_service.receive_upload(project.id, io.BytesIO(body), "second.csv")

        assert second.id != first.id
        assert second.duplicate_of == first.id
        assert original_path.read_bytes() == original_before
        with app.state.database.connection() as connection:
            rows = connection.execute(
                "SELECT stored_rel_path, duplicate_of FROM source_files WHERE project_id = ?",
                (project.id,),
            ).fetchall()
        assert len(rows) == 2
        assert rows[0]["stored_rel_path"] == rows[1]["stored_rel_path"]
        assert not app.state.workspace.staging_dir(project.id, second.id).exists()
        originals = [
            item
            for item in (app.state.workspace.project_dir(project.id) / "originals").rglob("*")
            if item.is_file()
        ]
        assert originals == [original_path]
        assert original_path.read_bytes() == body
