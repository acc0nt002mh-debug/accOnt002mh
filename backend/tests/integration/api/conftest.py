from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def api_app(settings_factory: Any, tmp_path: Any) -> FastAPI:
    settings: Settings = settings_factory(workspace_dir=tmp_path / "workspace")
    return create_app(settings)


@pytest.fixture
def api_context(api_app: FastAPI) -> Iterator[tuple[FastAPI, TestClient]]:
    with TestClient(
        api_app,
        base_url="http://127.0.0.1:8000",
        raise_server_exceptions=False,
    ) as client:
        yield api_app, client
