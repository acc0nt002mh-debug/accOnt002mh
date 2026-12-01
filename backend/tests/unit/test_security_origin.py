from fastapi.testclient import TestClient

_ALLOWED_ORIGIN = "http://localhost:5173"


def test_missing_origin_on_post_is_rejected(client: TestClient) -> None:
    response = client.post(
        "/api/v1/unknown",
        headers={"X-XADB-Client": "web"},
        json={},
    )

    assert response.status_code == 403
    assert response.json()["code"] == "ORIGIN_NOT_ALLOWED"


def test_foreign_origin_on_post_is_rejected(client: TestClient) -> None:
    response = client.post(
        "/api/v1/unknown",
        headers={"Origin": "http://evil.example", "X-XADB-Client": "web"},
        json={},
    )

    assert response.status_code == 403
    assert response.json()["code"] == "ORIGIN_NOT_ALLOWED"


def test_non_get_rejects_same_site_fetch_metadata(client: TestClient) -> None:
    response = client.post(
        "/api/v1/unknown",
        headers={
            "Origin": _ALLOWED_ORIGIN,
            "Sec-Fetch-Site": "same-site",
            "X-XADB-Client": "web",
        },
        json={},
    )

    assert response.status_code == 403
    assert response.json()["code"] == "ORIGIN_NOT_ALLOWED"


def test_allowed_origin_and_fetch_metadata_reach_routing(client: TestClient) -> None:
    response = client.post(
        "/api/v1/unknown",
        headers={
            "Origin": _ALLOWED_ORIGIN,
            "Sec-Fetch-Site": "same-origin",
            "X-XADB-Client": "web",
        },
        json={},
    )

    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


def test_production_backend_origin_is_allowed(settings_factory, client_factory) -> None:
    production_client = client_factory(settings_factory(env="prod"))
    response = production_client.post(
        "/api/v1/unknown",
        headers={
            "Origin": "http://127.0.0.1:8000",
            "Sec-Fetch-Site": "same-origin",
            "X-XADB-Client": "web",
        },
        json={},
    )

    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


def test_get_rejects_foreign_origin_and_cross_site_metadata(client: TestClient) -> None:
    foreign_origin = client.get(
        "/api/v1/health",
        headers={"Origin": "http://evil.example"},
    )
    cross_site = client.get(
        "/api/v1/health",
        headers={"Sec-Fetch-Site": "cross-site"},
    )

    assert foreign_origin.status_code == 403
    assert foreign_origin.json()["code"] == "ORIGIN_NOT_ALLOWED"
    assert cross_site.status_code == 403
    assert cross_site.json()["code"] == "ORIGIN_NOT_ALLOWED"
