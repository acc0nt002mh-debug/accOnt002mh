from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def _make_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "env": "dev",
        "host": "127.0.0.1",
        "port": 8000,
        "api_version": "1.0",
        "max_upload_bytes": 50_000_000,
        "max_rows_page": 1000,
        "sniff_sample_rows": 20_480,
        "workspace_dir": "data",
        "allowed_hosts": None,
        "allowed_origins": None,
        "import_roots": {},
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


@pytest.fixture
def settings_factory() -> Callable[..., Settings]:
    return _make_settings


@pytest.fixture
def settings() -> Settings:
    return _make_settings()


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(settings)


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        raise_server_exceptions=False,
    )


@pytest.fixture
def client_factory() -> Callable[[Settings | None], TestClient]:
    def factory(settings: Settings | None = None) -> TestClient:
        return TestClient(
            create_app(settings or _make_settings()),
            base_url="http://127.0.0.1:8000",
            raise_server_exceptions=False,
        )

    return factory
