from __future__ import annotations

from typing import cast

from fastapi import Request

from app.config import Settings
from app.datasets.service import DatasetService
from app.deletion.service import DeletionService
from app.idempotency.store import IdempotencyStore
from app.ingestion.resumable_service import UploadSessionService
from app.ingestion.service import SourceService
from app.jobs.service import JobService
from app.planner.service import PlannerService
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


def get_job_service(request: Request) -> JobService:
    return cast(JobService, request.app.state.job_service)


def get_dataset_service(request: Request) -> DatasetService:
    return cast(DatasetService, request.app.state.dataset_service)


def get_deletion_service(request: Request) -> DeletionService:
    return cast(DeletionService, request.app.state.deletion_service)


def get_upload_session_service(request: Request) -> UploadSessionService:
    return cast(UploadSessionService, request.app.state.upload_session_service)


def get_planner_service(request: Request) -> PlannerService:
    return cast(PlannerService, request.app.state.planner_service)
