from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.config import Settings
from app.main import create_app
from scripts.export_openapi import export_openapi, openapi_schema

BACKEND_ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT_PATH = BACKEND_ROOT / "openapi" / "openapi.json"


def _reference_schema() -> dict[str, Any]:
    settings = Settings(
        _env_file=None,
        env="dev",
        host="127.0.0.1",
        port=8000,
        api_version="1.0",
        import_roots={},
    )
    return create_app(settings).openapi()


def test_committed_snapshot_matches_the_real_fastapi_application() -> None:
    snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    actual = _reference_schema()

    assert snapshot == actual
    assert snapshot["info"]["version"] == "0.1.0"
    assert set(snapshot["paths"]) == {"/api/v1/health", "/api/v1/system/info"}
    assert "securitySchemes" not in snapshot.get("components", {})

    for path_item in snapshot["paths"].values():
        operation = path_item["get"]
        assert operation["x-xadb-read-only"] is True
        for status_code in ("403", "421", "500"):
            content = operation["responses"][status_code]["content"]
            assert set(content) == {"application/problem+json"}
            assert content["application/problem+json"]["schema"] == {
                "$ref": "#/components/schemas/Problem"
            }


def test_export_is_deterministic_and_uses_real_route_schemas(tmp_path: Path) -> None:
    destination = tmp_path / "openapi.json"

    export_openapi(destination)
    first_export = destination.read_bytes()
    export_openapi(destination)
    second_export = destination.read_bytes()

    assert first_export == second_export
    assert json.loads(first_export) == openapi_schema()
