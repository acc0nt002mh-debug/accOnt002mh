from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_app_lifespan_migrates_only_the_configured_temporary_workspace(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "isolated-workspace"
    settings = Settings(_env_file=None, host="127.0.0.1", port=18441, workspace_dir=workspace)
    app = create_app(settings)
    assert not workspace.exists()

    with TestClient(
        app,
        base_url="http://127.0.0.1:18441",
        raise_server_exceptions=False,
    ) as client:
        assert client.get("/api/v1/health").status_code == 200
        assert app.state.workspace.database_path == workspace / "meta.sqlite3"
        assert app.state.database.path == workspace / "meta.sqlite3"

    assert (workspace / "meta.sqlite3").is_file()
    assert not (Path(__file__).parents[3] / "data" / "meta.sqlite3").exists()
