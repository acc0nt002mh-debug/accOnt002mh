from __future__ import annotations

from typing import cast

from fastapi import Request

from app.config import Settings
from app.idempotency.store import IdempotencyStore
from app.ingestion.service import SourceService
from app.projects.service import ProjectService
from app.storage.sqlite import Database


def get_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def get_database(request: Request) -> Database:
    return cast(Database, request.app.state.database)


def get_project_service(request: Request) -> ProjectService:
    return cast(ProjectService, request.app.state.project_service)


def get_idempotency_store(request: Request) -> IdempotencyStore:
    return cast(IdempotencyStore, request.app.state.idempotency_store)


def get_source_service(request: Request) -> SourceService:
    return cast(SourceService, request.app.state.source_service)
