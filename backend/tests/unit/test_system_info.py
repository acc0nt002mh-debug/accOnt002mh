import platform
import re
from importlib import metadata
from typing import Any

from fastapi.testclient import TestClient

_PATH_PATTERN = re.compile(r"(?:\b[A-Z]:[\\/]|\\\\|/(?:home|Users|tmp|var|mnt)/)", re.IGNORECASE)


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [text for item in value for text in _strings(item)]
    if isinstance(value, dict):
        return [text for item in value.values() for text in _strings(item)]
    return []


def test_system_info_matches_runtime_and_config(
    client: TestClient,
    settings: Any,
) -> None:
    response = client.get("/api/v1/system/info")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "app_version",
        "python",
        "duckdb",
        "pyarrow",
        "api_version",
        "limits",
        "import_roots",
        "llm_mode",
    }
    assert body["app_version"] == metadata.version("x-agenticdb-backend")
    assert body["python"] == platform.python_version()
    assert body["duckdb"] == metadata.version("duckdb")
    assert body["pyarrow"] == metadata.version("pyarrow")
    assert body["api_version"] == settings.api_version
    assert body["limits"] == {
        "max_upload_bytes": settings.max_upload_bytes,
        "max_rows_page": settings.max_rows_page,
        "sniff_sample_rows": settings.sniff_sample_rows,
    }
    assert body["import_roots"] == []
    assert body["llm_mode"] == "off"
    assert not any(_PATH_PATTERN.search(text) for text in _strings(body))


def test_system_info_returns_root_labels_without_configured_paths(
    settings_factory: Any,
    client_factory: Any,
) -> None:
    settings = settings_factory(
        import_roots={"research": r"C:\private\datasets"},
    )
    response = client_factory(settings).get("/api/v1/system/info")

    assert response.status_code == 200
    assert response.json()["import_roots"] == [
        {"id": "research", "label": "Research"},
    ]
    assert not any(_PATH_PATTERN.search(text) for text in _strings(response.json()))
