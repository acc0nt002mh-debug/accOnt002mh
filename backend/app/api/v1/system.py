from __future__ import annotations

import platform
import re
from importlib import metadata
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from app.api.v1.deps import get_settings
from app.api.v1.response_docs import problem_responses, success_response
from app.config import Settings

router = APIRouter()
SettingsDependency = Annotated[Settings, Depends(get_settings)]
_ROOT_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


class HealthOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"]
    api_version: str


class LimitsOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_upload_bytes: int
    sync_import_max_bytes: int
    max_rows_page: int
    sniff_sample_rows: int


class ImportRootOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    label: str


class SystemInfoOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app_version: str
    python: str
    duckdb: str
    pyarrow: str
    api_version: str
    limits: LimitsOut
    import_roots: list[ImportRootOut]
    llm_mode: Literal["off"]


@router.get(
    "/health",
    response_model=HealthOut,
    responses={
        **problem_responses(
            {
                403: "Origin, fetch metadata, or client-header validation failed.",
                421: "The request host is not allowed.",
                500: "The backend encountered an internal error.",
            }
        ),
        200: success_response("Health check succeeded."),
    },
    openapi_extra={"x-xadb-read-only": True},
)
def health(settings: SettingsDependency) -> HealthOut:
    return HealthOut(status="ok", api_version=settings.api_version)


@router.get(
    "/system/info",
    response_model=SystemInfoOut,
    responses={
        **problem_responses(
            {
                403: "Origin, fetch metadata, or client-header validation failed.",
                421: "The request host is not allowed.",
                500: "The backend encountered an internal error.",
            }
        ),
        200: success_response("System information returned."),
    },
    openapi_extra={"x-xadb-read-only": True},
)
def system_info(settings: SettingsDependency) -> SystemInfoOut:
    roots = [
        ImportRootOut(
            id=root_id,
            label=root_id.replace("_", " ").replace("-", " ").title(),
        )
        for root_id in sorted(settings.import_roots)
        if _ROOT_ID.fullmatch(root_id)
    ]
    return SystemInfoOut(
        app_version=metadata.version("x-agenticdb-backend"),
        python=platform.python_version(),
        duckdb=metadata.version("duckdb"),
        pyarrow=metadata.version("pyarrow"),
        api_version=settings.api_version,
        limits=LimitsOut(
            max_upload_bytes=settings.max_upload_bytes,
            sync_import_max_bytes=settings.sync_import_max_bytes,
            max_rows_page=settings.max_rows_page,
            sniff_sample_rows=settings.sniff_sample_rows,
        ),
        import_roots=roots,
        llm_mode="off",
    )
