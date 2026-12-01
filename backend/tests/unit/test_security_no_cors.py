from fastapi.testclient import TestClient


def test_foreign_preflight_receives_no_cors_headers(client: TestClient) -> None:
    response = client.options(
        "/api/v1/health",
        headers={
            "Origin": "http://foreign.example",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "x-xadb-client",
        },
    )

    assert response.status_code == 403
    assert response.json()["code"] == "ORIGIN_NOT_ALLOWED"
    assert not any(name.lower().startswith("access-control-allow-") for name in response.headers)
    assert "*" not in response.headers.get("Access-Control-Allow-Origin", "")


def test_normal_api_response_emits_no_cors_headers(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert not any(name.lower().startswith("access-control-") for name in response.headers)
