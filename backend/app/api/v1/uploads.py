from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request, Response

from app.api.v1.deps import get_upload_session_service
from app.api.v1.response_docs import IDEMPOTENT_REPLAY_HEADER, problem_responses, success_response
from app.core.errors import DomainError
from app.ingestion.resumable_models import UploadSessionCreateIn, UploadSessionOut
from app.ingestion.resumable_service import UploadSessionService
from app.jobs.models import JobOut
from app.jobs.service import JobService

router = APIRouter(prefix="/projects")
UploadSessions = Annotated[UploadSessionService, Depends(get_upload_session_service)]
_COMMON_ERRORS = {
    403: "The request origin, fetch metadata, or client header is not allowed.",
    404: "The Project, upload session, or Source was not found.",
    409: "The Project, upload session, or chunk is in a conflicting state.",
    421: "The request host is not allowed.",
    500: "The backend encountered an internal error.",
    503: "The database or upload session is busy; retry the request.",
    507: "The workspace does not have sufficient storage capacity.",
}


def _single_header(
    request: Request, header: bytes, value: str | None, *, required: bool
) -> str | None:
    count = sum(1 for name, _ in request.scope.get("headers", []) if name.lower() == header)
    if count > 1 or (required and (count != 1 or not value)):
        raise DomainError(
            "VALIDATION_ERROR",
            "A required request header must appear exactly once.",
            status_code=422,
        )
    return value


@router.post(
    "/{pid}/upload-sessions",
    status_code=201,
    response_model=UploadSessionOut,
    operation_id="create_upload_session",
    responses={
        **problem_responses(
            {
                **_COMMON_ERRORS,
                413: "The original file exceeds the configured maximum size.",
                422: "The upload metadata or idempotency key is invalid.",
            }
        ),
        201: success_response(
            "Resumable upload session created.", extra_headers=IDEMPOTENT_REPLAY_HEADER
        ),
    },
)
def create_upload_session(
    pid: str,
    body: UploadSessionCreateIn,
    request: Request,
    response: Response,
    service: UploadSessions,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
) -> UploadSessionOut:
    key = _single_header(request, b"idempotency-key", idempotency_key, required=True)
    if key is None:
        raise DomainError("VALIDATION_ERROR", "Idempotency-Key is required.", status_code=422)
    result = service.create(pid, body, idempotency_key=key, idempotency_path=request.url.path)
    if result.replay:
        response.headers["Idempotent-Replay"] = "true"
    return result.session


@router.get(
    "/{pid}/upload-sessions/{uid}",
    response_model=UploadSessionOut,
    operation_id="get_upload_session",
    openapi_extra={"x-xadb-read-only": True},
    responses={
        **problem_responses({**_COMMON_ERRORS, 422: "The request is invalid."}),
        200: success_response("Upload session state and accepted chunk indexes returned."),
    },
)
def get_upload_session(pid: str, uid: str, service: UploadSessions) -> UploadSessionOut:
    return service.get(pid, uid)


@router.put(
    "/{pid}/upload-sessions/{uid}/chunks/{index}",
    response_model=UploadSessionOut,
    operation_id="put_upload_chunk",
    responses={
        **problem_responses(
            {
                **_COMMON_ERRORS,
                413: "The chunk exceeds its declared range.",
                422: "The chunk range or checksum is invalid.",
            }
        ),
        200: success_response("Upload chunk accepted or identical retry confirmed."),
    },
)
async def put_upload_chunk(
    pid: str,
    uid: str,
    index: int,
    request: Request,
    service: UploadSessions,
    chunk_sha256: Annotated[str, Header(alias="X-Chunk-SHA256")],
) -> UploadSessionOut:
    checksum = _single_header(request, b"x-chunk-sha256", chunk_sha256, required=True)
    content_lengths = [
        value
        for name, value in request.scope.get("headers", [])
        if name.lower() == b"content-length"
    ]
    if len(content_lengths) > 1:
        raise DomainError(
            "VALIDATION_ERROR", "Content-Length must appear at most once.", status_code=422
        )
    content_length: int | None = None
    if content_lengths:
        try:
            raw = content_lengths[0].decode("ascii")
            if not raw.isdecimal():
                raise ValueError
            content_length = int(raw)
        except (UnicodeDecodeError, ValueError):
            raise DomainError(
                "VALIDATION_ERROR", "Content-Length is invalid.", status_code=422
            ) from None
    if checksum is None:
        raise DomainError("VALIDATION_ERROR", "X-Chunk-SHA256 is required.", status_code=422)
    return await service.store_chunk(
        pid,
        uid,
        index,
        request.stream(),
        chunk_sha256=checksum,
        content_length=content_length,
    )


@router.post(
    "/{pid}/upload-sessions/{uid}/finalize",
    status_code=202,
    response_model=JobOut,
    operation_id="finalize_upload_session",
    responses={
        **problem_responses(
            {**_COMMON_ERRORS, 422: "The upload session is invalid or incomplete."}
        ),
        202: success_response("Source assembly Job accepted."),
    },
)
def finalize_upload_session(pid: str, uid: str, service: UploadSessions) -> JobOut:
    return JobService.output(service.finalize(pid, uid))


@router.post(
    "/{pid}/upload-sessions/{uid}/cancel",
    response_model=UploadSessionOut,
    operation_id="cancel_upload_session",
    responses={
        **problem_responses({**_COMMON_ERRORS, 422: "The upload session cannot be cancelled."}),
        200: success_response("Upload session cancellation recorded."),
    },
)
def cancel_upload_session(pid: str, uid: str, service: UploadSessions) -> UploadSessionOut:
    return service.cancel(pid, uid)
