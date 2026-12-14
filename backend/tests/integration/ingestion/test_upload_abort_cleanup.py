from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.actors import Actor
from app.core.errors import DomainError
from app.main import create_app
from app.projects.models import ProjectCreate


def test_stream_abort_marks_attempt_failed_audits_and_removes_staging(
    tmp_path: Path,
    settings_factory: Any,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sentinel = r"XADB_PRIVATE_SENTINEL_C:\Users\synthetic\secret.csv"

    class AbortedUpload:
        def __init__(self) -> None:
            self.calls = 0

        def read(self, _size: int = -1) -> bytes:
            self.calls += 1
            if self.calls == 1:
                return b"a,b\n1,2\n"
            raise OSError(5, "XADB_PRIVATE_INTAKE_MESSAGE", sentinel)

    app = create_app(settings_factory(workspace_dir=tmp_path / "workspace"))
    with TestClient(app, base_url="http://127.0.0.1:8000"):
        project = app.state.project_service.create(ProjectCreate(name="Abort test"), Actor())
        with pytest.raises(DomainError) as failure:
            with caplog.at_level(logging.ERROR, logger="xagenticdb"):
                app.state.source_service.receive_upload(
                    project.id,
                    AbortedUpload(),
                    "partial.csv",  # type: ignore[arg-type]
                )
        assert failure.value.code == "INTERNAL_ERROR"
        assert sentinel not in failure.value.detail
        assert "XADB_PRIVATE_INTAKE_MESSAGE" not in caplog.text
        assert sentinel not in caplog.text
        assert all(sentinel not in record.getMessage() for record in caplog.records)
        captured_stderr = capsys.readouterr().err
        assert "XADB_PRIVATE_INTAKE_MESSAGE" not in captured_stderr
        assert sentinel not in captured_stderr

        with app.state.database.connection() as connection:
            row = connection.execute(
                "SELECT id, status FROM source_files WHERE project_id = ?", (project.id,)
            ).fetchone()
            assert row is not None and row["status"] == "failed"
            actions = [
                item["action"]
                for item in connection.execute(
                    "SELECT action FROM audit_events WHERE project_id = ? ORDER BY seq",
                    (project.id,),
                )
            ]
            assert actions == ["project.created", "source.receive_started", "source.failed"]
            assert app.state.audit_service.verify_chain(connection).ok
        assert not app.state.workspace.staging_dir(project.id, row["id"]).exists()
