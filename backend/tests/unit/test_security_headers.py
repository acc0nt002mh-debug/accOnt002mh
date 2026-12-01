from fastapi.testclient import TestClient

_REQUIRED_HEADERS = {
    "X-API-Version": "1",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "X-Frame-Options": "DENY",
}


def _assert_hardened(response: object) -> None:
    headers = response.headers  # type: ignore[attr-defined]
    for name, value in _REQUIRED_HEADERS.items():
        assert headers[name] == value
    assert headers["X-Request-ID"]
    assert "Set-Cookie" not in headers


def test_success_and_problem_responses_are_hardened(client: TestClient) -> None:
    success = client.get("/api/v1/health")
    problem = client.get("/api/v1/unknown")

    _assert_hardened(success)
    _assert_hardened(problem)
    assert success.status_code == 200
    assert problem.status_code == 404
    assert problem.headers["content-type"].startswith("application/problem+json")
