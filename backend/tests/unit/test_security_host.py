import pytest
from fastapi.testclient import TestClient


@pytest.mark.parametrize(
    "host",
    [
        "evil.com",
        "127.0.0.1.evil.com",
        "127.0.0.1:8001",
        "localhost:not-a-port",
        "",
    ],
)
def test_unconfigured_or_malformed_host_is_rejected(
    client: TestClient,
    host: str,
) -> None:
    response = client.get("/api/v1/health", headers={"host": host})

    assert response.status_code == 421
    assert response.json()["code"] == "HOST_NOT_ALLOWED"


@pytest.mark.parametrize("host", ["localhost:8000", "127.0.0.1:8000", "[::1]:8000"])
def test_supported_exact_loopback_hosts_are_accepted(
    client: TestClient,
    host: str,
) -> None:
    response = client.get("/api/v1/health", headers={"host": host})

    assert response.status_code == 200
