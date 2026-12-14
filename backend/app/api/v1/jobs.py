from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from starlette.responses import Response, StreamingResponse

from app.api.v1.deps import (
    get_dataset_service,
    get_job_service,
    get_project_service,
    get_source_service,
)
from app.api.v1.response_docs import IDEMPOTENT_REPLAY_HEADER, problem_responses, success_response
from app.core.errors import DomainError
from app.datasets.service import DatasetService
from app.idempotency.store import validate_idempotency_key
from app.ingestion.service import SourceService
from app.jobs.models import ConversionCreateIn, JobOut, JobPage
from app.jobs.service import JobService
from app.projects.service import ProjectService

router = APIRouter(prefix="/projects")
JobServiceDependency = Annotated[JobService, Depends(get_job_service)]
ProjectServiceDependency = Annotated[ProjectService, Depends(get_project_service)]
SourceServiceDependency = Annotated[SourceService, Depends(get_source_service)]
DatasetServiceDependency = Annotated[DatasetService, Depends(get_dataset_service)]
_EVENT_ID = re.compile(r"^(0|[1-9][0-9]{0,17})$")
_COMMON_GUARD_ERRORS = {
    403: "Origin, fetch metadata, or client-header validation failed.",
    421: "The request host is not allowed.",
    500: "The backend encountered an internal error.",
    503: "The database is busy; retry the request.",
}


def _single_idempotency_key(request: Request, value: str) -> str:
    if (
        sum(1 for name, _ in request.scope.get("headers", []) if name.lower() == b"idempotency-key")
        > 1
    ):
        raise DomainError(
            "VALIDATION_ERROR",
            "The Idempotency-Key header must appear exactly once.",
            status_code=422,
        )
    return validate_idempotency_key(value)


def _last_event_id(request: Request, header: str | None) -> int:
    values = request.headers.getlist("last-event-id")
    if len(values) > 1:
        raise DomainError(
            "VALIDATION_ERROR", "Last-Event-ID must appear at most once.", status_code=422
        )
    if header is None:
        return 0
    if not _EVENT_ID.fullmatch(header):
        raise DomainError(
            "VALIDATION_ERROR", "Last-Event-ID must be a non-negative integer.", status_code=422
        )
    return int(header)


def _event_text(event: str, event_id: int, payload: object) -> str:
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return f"id: {event_id}\nevent: {event}\ndata: {data}\n\n"


@router.post(
    "/{pid}/datasets/{did}/sources/{sid}/conversions",
    status_code=202,
    response_model=JobOut,
    operation_id="create_dataset_source_conversion_job",
    responses={
        **problem_responses(
            {
                **_COMMON_GUARD_ERRORS,
                404: "The Project, Dataset, or Source was not found in the requested Project.",
                409: "The Project is archived or the Source is not ready.",
                422: "The request is invalid or the idempotency key was reused.",
            }
        ),
        202: success_response("Conversion Job accepted.", extra_headers=IDEMPOTENT_REPLAY_HEADER),
    },
)
def create_source_conversion(
    pid: str,
    did: str,
    sid: str,
    body: ConversionCreateIn,
    request: Request,
    response: Response,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
    jobs: JobServiceDependency,
    projects: ProjectServiceDependency,
    sources: SourceServiceDependency,
    datasets: DatasetServiceDependency,
) -> JobOut:
    key = _single_idempotency_key(request, idempotency_key)
    return _create_conversion(
        pid=pid,
        did=did,
        sid=sid,
        body=body,
        key=key,
        request=request,
        response=response,
        jobs=jobs,
        projects=projects,
        sources=sources,
        datasets=datasets,
    )


@router.post(
    "/{pid}/sources/{sid}/conversions",
    status_code=202,
    response_model=JobOut,
    operation_id="create_legacy_source_conversion_job",
    deprecated=True,
    responses={
        **problem_responses(
            {
                **_COMMON_GUARD_ERRORS,
                404: "The Project, Dataset, or Source was not found in the requested Project.",
                409: "The Project is archived or the Source is not ready.",
                422: "An explicit Dataset ID is required on the deprecated Source-only route.",
            }
        ),
        202: success_response("Conversion Job accepted.", extra_headers=IDEMPOTENT_REPLAY_HEADER),
    },
)
def create_legacy_source_conversion(
    pid: str,
    sid: str,
    body: ConversionCreateIn,
    request: Request,
    response: Response,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
    jobs: JobServiceDependency,
    projects: ProjectServiceDependency,
    sources: SourceServiceDependency,
    datasets: DatasetServiceDependency,
) -> JobOut:
    if body.dataset_id is None:
        raise DomainError(
            "DATASET_REQUIRED",
            "Select or create a Dataset and use the Dataset-targeted conversion route.",
            status_code=422,
        )
    key = _single_idempotency_key(request, idempotency_key)
    return _create_conversion(
        pid=pid,
        did=body.dataset_id,
        sid=sid,
        body=body,
        key=key,
        request=request,
        response=response,
        jobs=jobs,
        projects=projects,
        sources=sources,
        datasets=datasets,
    )


def _create_conversion(
    *,
    pid: str,
    did: str,
    sid: str,
    body: ConversionCreateIn,
    key: str,
    request: Request,
    response: Response,
    jobs: JobService,
    projects: ProjectService,
    sources: SourceService,
    datasets: DatasetService,
) -> JobOut:
    if body.dataset_id is not None and body.dataset_id != did:
        raise DomainError(
            "DATASET_ID_MISMATCH",
            "The Dataset in the request body must match the Dataset in the route.",
            status_code=422,
        )
    project = projects.get(pid)
    if project.status != "active":
        raise DomainError(
            "PROJECT_ARCHIVED", "Archived Projects cannot start ingestion Jobs.", status_code=409
        )
    source = sources.get_for_project(pid, sid)
    datasets.get_dataset(pid, did)
    if source.status != "stored" or source.sha256 is None or source.size_bytes is None:
        raise DomainError(
            "SOURCE_NOT_READY", "Only a stored Source can be converted.", status_code=409
        )
    result = jobs.create_conversion(
        project_id=pid,
        dataset_id=did,
        source_id=sid,
        idempotency_key=key,
        idempotency_path=request.url.path,
        options=body.options.model_dump(mode="json"),
    )
    if result.replay:
        response.headers["Idempotent-Replay"] = "true"
    return jobs.output(result.job)


@router.get(
    "/{pid}/jobs",
    response_model=JobPage,
    operation_id="list_project_jobs",
    openapi_extra={"x-xadb-read-only": True},
    responses={
        **problem_responses(
            {
                **_COMMON_GUARD_ERRORS,
                404: "The Project was not found.",
                422: "The request is invalid.",
            }
        ),
        200: success_response("Recent Jobs returned for this Project."),
    },
)
def list_project_jobs(pid: str, jobs: JobServiceDependency) -> JobPage:
    return jobs.list_for_project(pid)


@router.get(
    "/{pid}/jobs/{jid}",
    response_model=JobOut,
    operation_id="get_job",
    openapi_extra={"x-xadb-read-only": True},
    responses={
        **problem_responses(
            {**_COMMON_GUARD_ERRORS, 404: "The Job was not found.", 422: "The request is invalid."}
        ),
        200: success_response("Job state returned."),
    },
)
def get_job(pid: str, jid: str, jobs: JobServiceDependency) -> JobOut:
    return jobs.output(jobs.get(pid, jid))


@router.post(
    "/{pid}/jobs/{jid}/cancel",
    status_code=202,
    response_model=JobOut,
    operation_id="cancel_job",
    responses={
        **problem_responses(
            {**_COMMON_GUARD_ERRORS, 404: "The Job was not found.", 422: "The request is invalid."}
        ),
        202: success_response("Cancellation accepted or Job is already terminal."),
    },
)
def cancel_job(pid: str, jid: str, jobs: JobServiceDependency) -> JobOut:
    return jobs.output(jobs.cancel(pid, jid))


@router.get(
    "/{pid}/jobs/{jid}/events",
    operation_id="stream_job_events",
    openapi_extra={"x-xadb-read-only": True},
    responses={
        **problem_responses(
            {**_COMMON_GUARD_ERRORS, 404: "The Job was not found.", 422: "The request is invalid."}
        ),
        200: {
            **success_response("Replayable job events as server-sent events."),
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        },
    },
)
async def stream_job_events(
    pid: str,
    jid: str,
    request: Request,
    jobs: JobServiceDependency,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    cursor = _last_event_id(request, last_event_id)
    jobs.get(pid, jid)

    async def stream() -> AsyncIterator[str]:
        nonlocal cursor
        while not await request.is_disconnected():
            batch = jobs.events_since(pid, jid, cursor)
            if batch.snapshot is not None:
                cursor = batch.snapshot.last_event_id
                yield _event_text("snapshot", cursor, batch.snapshot.model_dump(mode="json"))
            for event in batch.events:
                cursor = event.event_id
                yield _event_text(event.event_type, event.event_id, event.model_dump(mode="json"))
            latest = jobs.get(pid, jid)
            if (
                latest.state in {"succeeded", "failed", "cancelled"}
                and cursor >= latest.last_event_id
            ):
                return
            yield ": heartbeat\n\n"
            await asyncio.sleep(0.5)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
