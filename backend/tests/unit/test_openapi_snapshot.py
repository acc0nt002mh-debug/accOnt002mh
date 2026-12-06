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
    assert snapshot["info"]["version"] == "0.3.0"
    assert set(snapshot["paths"]) == {
        "/api/v1/health",
        "/api/v1/system/info",
        "/api/v1/projects",
        "/api/v1/projects/{pid}",
        "/api/v1/projects/{pid}/workflow",
        "/api/v1/projects/{pid}/sources",
        "/api/v1/projects/{pid}/sources/import-path",
        "/api/v1/sources/{sid}",
    }
    assert "securitySchemes" not in snapshot.get("components", {})

    expected_operations = {
        ("post", "/api/v1/projects"): "create_project",
        ("get", "/api/v1/projects"): "list_projects",
        ("get", "/api/v1/projects/{pid}"): "get_project",
        ("patch", "/api/v1/projects/{pid}"): "patch_project",
        ("get", "/api/v1/projects/{pid}/workflow"): "get_project_workflow",
        ("post", "/api/v1/projects/{pid}/sources"): "upload_project_source",
        ("post", "/api/v1/projects/{pid}/sources/import-path"): "import_project_source_path",
        ("get", "/api/v1/projects/{pid}/sources"): "list_project_sources",
        ("get", "/api/v1/sources/{sid}"): "get_source",
    }
    for (method, path), operation_id in expected_operations.items():
        operation = snapshot["paths"][path][method]
        assert operation["operationId"] == operation_id

    upload_responses = snapshot["paths"]["/api/v1/projects/{pid}/sources"]["post"]["responses"]
    assert "400" in upload_responses
    assert "multiple Content-Type headers" in upload_responses["400"]["description"]

    get_operations = [
        operation
        for path_item in snapshot["paths"].values()
        for method, operation in path_item.items()
        if method.lower() == "get"
    ]
    assert len(get_operations) == 7
    assert all(operation.get("x-xadb-read-only") is True for operation in get_operations)

    for path_item in snapshot["paths"].values():
        for _method, operation in path_item.items():
            for status_code, response in operation["responses"].items():
                headers = response.get("headers", {})
                assert {"X-API-Version", "X-Request-ID"}.issubset(headers)
                content = response.get("content", {})
                if int(status_code) >= 400:
                    assert set(content) == {"application/problem+json"}
                    assert content["application/problem+json"]["schema"] == {
                        "$ref": "#/components/schemas/Problem"
                    }
                if "application/problem+json" in content:
                    assert set(content) == {"application/problem+json"}
                    assert content["application/problem+json"]["schema"] == {
                        "$ref": "#/components/schemas/Problem"
                    }
                if status_code == "201" and operation.get("operationId") in {
                    "create_project",
                    "import_project_source_path",
                }:
                    assert "Idempotent-Replay" in headers

    create_parameters = snapshot["paths"]["/api/v1/projects"]["post"]["parameters"]
    key_parameter = next(
        parameter for parameter in create_parameters if parameter["name"] == "Idempotency-Key"
    )
    assert key_parameter["in"] == "header"
    assert key_parameter["required"] is False
    key_schema = next(
        option for option in key_parameter["schema"]["anyOf"] if option.get("type") == "string"
    )
    assert key_schema["minLength"] == 1
    assert key_schema["maxLength"] == 128
    assert key_schema["pattern"] == r"^[\x00-\x7F]{1,128}$"

    list_parameters = snapshot["paths"]["/api/v1/projects"]["get"]["parameters"]
    sort_parameter = next(parameter for parameter in list_parameters if parameter["name"] == "sort")
    assert sort_parameter["in"] == "query"
    assert sort_parameter["required"] is False
    sort_schema = next(
        option for option in sort_parameter["schema"]["anyOf"] if option.get("type") == "string"
    )
    assert sort_schema["type"] == "string"
    assert "Repeated or comma-separated values are rejected" in sort_parameter["description"]

    required_client_header = {
        "name": "X-XADB-Client",
        "in": "header",
    }
    write_methods = {"post", "put", "patch", "delete", "options", "head", "trace"}
    write_operations = [
        (method.lower(), path, operation)
        for path, path_item in snapshot["paths"].items()
        for method, operation in path_item.items()
        if method.lower() in write_methods
    ]
    assert len(write_operations) == 4
    for method, path, operation in write_operations:
        operation_parameters = operation.get("parameters", [])
        matches = [
            parameter
            for parameter in operation_parameters
            if {"name": parameter["name"], "in": parameter["in"]} == required_client_header
        ]
        assert len(matches) == 1, f"Missing runtime-required header on {method.upper()} {path}"
        assert matches[0]["required"] is True
        assert matches[0]["schema"]["enum"] == ["web"]
    for path_item in snapshot["paths"].values():
        for method, operation in path_item.items():
            if method.lower() == "get":
                assert all(
                    parameter["name"] != "X-XADB-Client"
                    for parameter in operation.get("parameters", [])
                )


def test_export_is_deterministic_and_uses_real_route_schemas(tmp_path: Path) -> None:
    destination = tmp_path / "openapi.json"

    export_openapi(destination)
    first_export = destination.read_bytes()
    export_openapi(destination)
    second_export = destination.read_bytes()

    assert first_export == second_export
    assert json.loads(first_export) == openapi_schema()
