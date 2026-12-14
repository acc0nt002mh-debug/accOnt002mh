import re

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import create_app

_AUTH_PATH = re.compile(r"/(?:login|logout|session|token|auth|register)(?:/|$)", re.IGNORECASE)


def test_openapi_and_prod_docs_contain_no_authentication_artifacts(
    settings_factory,
) -> None:
    app = create_app(settings_factory(env="prod"))

    assert isinstance(app, FastAPI)
    assert app.docs_url is None
    assert app.redoc_url is None
    assert app.openapi_url is None

    schema = app.openapi()
    assert "securitySchemes" not in schema.get("components", {})
    assert not any(_AUTH_PATH.search(path) for path in schema["paths"])


def test_unknown_auth_routes_are_not_found_and_never_set_cookies(
    settings_factory,
) -> None:
    client = TestClient(
        create_app(settings_factory()),
        base_url="http://127.0.0.1:8000",
        raise_server_exceptions=False,
    )
    for path in (
        "/api/v1/login",
        "/api/v1/logout",
        "/api/v1/session",
        "/api/v1/token",
        "/api/v1/auth",
        "/api/v1/register",
    ):
        response = client.get(path)
        assert response.status_code == 404
        assert response.json()["code"] == "NOT_FOUND"
        assert "Set-Cookie" not in response.headers
