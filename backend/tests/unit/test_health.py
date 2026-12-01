import re
from typing import Any

from fastapi.testclient import TestClient


def test_health_is_minimal_and_has_security_headers(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "api_version": "1.0"}
    assert set(response.json()) == {"status", "api_version"}
    assert response.headers["X-API-Version"] == "1"
    assert re.fullmatch(r"[0-7][0-9A-HJKMNP-TV-Z]{25}", response.headers["X-Request-ID"])
    assert "python" not in response.json()
    assert "duckdb" not in response.json()
    assert "pyarrow" not in response.json()
    _ = Any
