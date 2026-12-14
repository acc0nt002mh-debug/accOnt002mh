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
    if values["env"] == "dev" and values["allowed_origins"] is None:
        # Include legacy origins for existing unit cases; shipped dev config uses 5262 only.
        values["allowed_origins"] = (
            "http://localhost:5173,http://127.0.0.1:5173,http://127.0.0.1:5262"
        )
    return Settings(_env_file=None, **values)


@pytest.fixture
def settings_factory(tmp_path_factory: pytest.TempPathFactory) -> Callable[..., Settings]:
    def factory(**overrides: Any) -> Settings:
        overrides.setdefault("workspace_dir", tmp_path_factory.mktemp("xadb-workspace"))
        return _make_settings(**overrides)

    return factory


@pytest.fixture
def settings(settings_factory: Callable[..., Settings]) -> Settings:
    return settings_factory()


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
        active_settings = settings or _make_settings()
        host = active_settings.host
        display_host = f"[{host}]" if ":" in host else host
        return TestClient(
            create_app(active_settings),
            base_url=f"http://{display_host}:{active_settings.port}",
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
