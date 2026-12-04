from __future__ import annotations

import hashlib
import stat
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.core.actors import Actor
from app.main import create_app
from app.projects.models import ProjectCreate
from tests.fixtures.generate import write_generated_file


def test_streamed_upload_matches_independent_sha256_and_keeps_original_read_only(
    tmp_path: Path, settings_factory: Any
) -> None:
    generated = tmp_path / "generated.csv"
    size_bytes = 8 * 1024 * 1024 + 37
    expected_digest = write_generated_file(generated, size_bytes)
    with generated.open("rb") as source:
        independent_digest = hashlib.file_digest(source, "sha256").hexdigest()
    assert independent_digest == expected_digest

    app = create_app(settings_factory(workspace_dir=tmp_path / "workspace"))
    with TestClient(app, base_url="http://127.0.0.1:8000"):
        project = app.state.project_service.create(ProjectCreate(name="Hash test"), Actor())
        with generated.open("rb") as source:
            stored = app.state.source_service.receive_upload(project.id, source, "generated.csv")

        with app.state.database.connection() as connection:
            row = connection.execute(
                "SELECT stored_rel_path, sha256, size_bytes FROM source_files WHERE id = ?",
                (stored.id,),
            ).fetchone()
            assert row is not None
            destination = app.state.workspace.resolve_relative(row["stored_rel_path"])
            with destination.open("rb") as persisted:
                assert hashlib.file_digest(persisted, "sha256").hexdigest() == expected_digest
            assert row["sha256"] == expected_digest
            assert row["size_bytes"] == size_bytes
            assert destination.stat().st_mode & stat.S_IWRITE == 0
        with destination.open("rb") as stored_file, generated.open("rb") as original_file:
            assert stored_file.read(32) == original_file.read(32)
        assert list(app.state.workspace.staging_dir(project.id, stored.id).parent.glob("*")) == []
