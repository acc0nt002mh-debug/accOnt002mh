from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from itertools import count
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.storage.migrate import Migrator
from app.storage.sqlite import Database
from app.storage.workspace import Workspace


class FrozenClock:
    def __init__(self, value: datetime | None = None) -> None:
        self.value = value or datetime(2026, 12, 3, tzinfo=UTC)

    def now(self) -> datetime:
        return self.value

    def advance(self, delta: timedelta) -> None:
        self.value += delta


def _make_sequential_ids(start: int = 1) -> Callable[[], str]:
    values = count(start)

    def make_id() -> str:
        return f"{next(values):026d}"

    return make_id


@pytest.fixture
def sequential_ids() -> Callable[[], str]:
    return _make_sequential_ids()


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


@pytest.fixture
def frozen_clock() -> FrozenClock:
    return FrozenClock()


@pytest.fixture
def workspace(tmp_path: Any) -> Workspace:
    result = Workspace(tmp_path / "workspace")
    result.ensure_layout()
    return result


@pytest.fixture
def database(workspace: Workspace) -> Database:
    database = Database(workspace.database_path)
    Migrator(database).apply_all()
    return database
