import pytest
from fastapi.testclient import TestClient

_ALLOWED_ORIGIN = "http://localhost:5173"


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
def test_non_get_requests_require_custom_client_header(
    client: TestClient,
    method: str,
) -> None:
    response = client.request(
        method,
        "/api/v1/unknown",
        headers={"Origin": _ALLOWED_ORIGIN},
        json={},
    )

    assert response.status_code == 403
    assert response.json()["code"] == "CSRF_HEADER_MISSING"


def test_get_does_not_require_custom_client_header(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
