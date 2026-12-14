from __future__ import annotations

from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, File, Header, Query, Request, UploadFile
from pydantic import ValidationError
from starlette.responses import Response

from app.api.v1.deps import get_source_service
from app.api.v1.response_docs import (
    IDEMPOTENT_REPLAY_HEADER,
    problem_responses,
    success_response,
)
from app.api.v1.safe_multipart import SourceUploadRoute
from app.core.actors import Actor
from app.core.errors import DomainError
from app.idempotency.store import validate_idempotency_key
from app.ingestion.models import (
    ImportPathIn,
    SourceOut,
    SourcePage,
    SourcePageQuery,
    SourceSort,
)
from app.ingestion.service import IdempotencyContext, ImportPathResult, SourceService

router = APIRouter(route_class=SourceUploadRoute)
SourceServiceDependency = Annotated[SourceService, Depends(get_source_service)]

_COMMON_GUARD_ERRORS = {
    403: "The request origin, fetch metadata, client header, or local path is not allowed.",
    421: "The request host is not allowed.",
    500: "The backend encountered an internal error.",
    503: "The database is busy; retry the request.",
}


def _field_error(location: list[str], code: str, message: str) -> DomainError:
    return DomainError(
        "VALIDATION_ERROR",
        "One or more request fields are invalid.",
        status_code=422,
        errors=[{"loc": location, "code": code, "message": message}],
    )


def _duplicate_idempotency_header(request: Request) -> bool:
    return (
        sum(
            1
            for name, _value in request.scope.get("headers", [])
            if name.lower() == b"idempotency-key"
        )
        > 1
    )


def _source_page_query(sort_values: list[str], limit: int, cursor: str | None) -> SourcePageQuery:
    values = [part for value in sort_values for part in value.split(",")]
    if len(values) > 1:
        raise DomainError(
            "SORT_NOT_ALLOWED",
            "Source lists accept one explicit sort field.",
            status_code=422,
        )
    sort = SourceSort(field="created_at", direction="desc")
    if values:
        field, separator, direction = values[0].partition(":")
        if not separator or not field or not direction:
            raise _field_error(["query", "sort"], "INVALID_SORT", "The sort value is invalid.")
        if field not in {"created_at", "original_name", "size_bytes"}:
            raise _field_error(
                ["query", "sort"],
                "UNSUPPORTED_SORT_FIELD",
                "The requested source sort field is not supported.",
            )
        if direction not in {"asc", "desc"}:
            raise _field_error(
                ["query", "sort"],
                "INVALID_SORT_DIRECTION",
                "The sort direction must be asc or desc.",
            )
        try:
            sort = SourceSort(field=cast(Any, field), direction=cast(Any, direction))
        except ValidationError:
            raise _field_error(
                ["query", "sort"], "INVALID_SORT", "The sort value is invalid."
            ) from None
    return SourcePageQuery(sort=sort, limit=limit, cursor=cursor)


@router.post(
    "/projects/{pid}/sources",
    status_code=201,
    response_model=SourceOut,
    operation_id="upload_project_source",
    responses={
        **problem_responses(
            {
                **_COMMON_GUARD_ERRORS,
                400: "The request contains multiple Content-Type headers.",
                404: "The project was not found.",
                409: "The project is archived.",
                413: "The uploaded file exceeds the configured limit.",
                422: "The file format is not supported.",
                507: "The workspace does not have sufficient disk space.",
            }
        ),
        201: success_response("Source uploaded and stored."),
    },
)
def upload_project_source(
    pid: str,
    source_service: SourceServiceDependency,
    file: Annotated[UploadFile, File(description="Original source file to store immutably.")],
) -> SourceOut:
    if not file.filename:
        raise _field_error(["body", "file"], "MISSING_FILENAME", "A filename is required.")
    file.file.seek(0)
    return source_service.receive_upload(
        pid,
        file.file,
        file.filename,
        file.size,
        Actor(),
    )


@router.post(
    "/projects/{pid}/sources/import-path",
    status_code=201,
    response_model=SourceOut,
    operation_id="import_project_source_path",
    responses={
        **problem_responses(
            {
                **_COMMON_GUARD_ERRORS,
                404: "The project or import file was not found.",
                409: "The project is archived.",
                413: "The file exceeds the synchronous import limit.",
                422: "The request is invalid or an idempotency key was reused.",
                507: "The workspace does not have sufficient disk space.",
            }
        ),
        201: success_response(
            "Source imported and stored.", extra_headers=IDEMPOTENT_REPLAY_HEADER
        ),
    },
)
def import_project_source_path(
    pid: str,
    request: Request,
    command: ImportPathIn,
    source_service: SourceServiceDependency,
    idempotency_key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            min_length=1,
            max_length=128,
            pattern=r"^[\x00-\x7F]{1,128}$",
            description="Optional idempotency key containing 1–128 ASCII characters.",
        ),
    ] = None,
) -> SourceOut | Response:
    if _duplicate_idempotency_header(request):
        raise _field_error(
            ["header", "Idempotency-Key"],
            "DUPLICATE_HEADER",
            "Provide at most one Idempotency-Key header.",
        )
    checked_key = validate_idempotency_key(idempotency_key) if idempotency_key is not None else None
    context = (
        IdempotencyContext(
            key=checked_key,
            method="POST",
            path=request.url.path,
            request_body=command.model_dump(mode="json", exclude_unset=True),
        )
        if checked_key is not None
        else None
    )
    result: ImportPathResult = source_service.import_from_path(
        pid,
        command,
        Actor(),
        idempotency=context,
    )
    if result.response_body is not None:
        headers = {"Idempotent-Replay": "true"} if result.replay else None
        return Response(
            content=result.response_body.encode("utf-8"),
            status_code=201,
            headers=headers,
            media_type="application/json",
        )
    if result.source is None:
        raise RuntimeError("Source import did not return a response.")
    return result.source


@router.get(
    "/projects/{pid}/sources",
    response_model=SourcePage,
    operation_id="list_project_sources",
    openapi_extra={"x-xadb-read-only": True},
    responses={
        **problem_responses(
            {
                **_COMMON_GUARD_ERRORS,
                400: "The cursor is invalid for this source list.",
                404: "The project was not found.",
                422: "The source list query is invalid.",
            }
        ),
        200: success_response("Source page returned."),
    },
)
def list_project_sources(
    pid: str,
    request: Request,
    source_service: SourceServiceDependency,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = Query(default=None),
    sort: Annotated[
        str | None,
        Query(
            description=(
                "One source sort value in field:direction form, using created_at, original_name, "
                "or size_bytes; the server appends id ascending."
            )
        ),
    ] = None,
) -> SourcePage:
    query = _source_page_query(request.query_params.getlist("sort"), limit, cursor)
    return source_service.list(pid, query)


@router.get(
    "/projects/{pid}/sources/{sid}",
    response_model=SourceOut,
    operation_id="get_project_source",
    openapi_extra={"x-xadb-read-only": True},
    responses={
        **problem_responses(
            {
                **_COMMON_GUARD_ERRORS,
                404: "The source was not found in the requested Project.",
                422: "The source identifier is invalid.",
            }
        ),
        200: success_response("Project source returned."),
    },
)
def get_project_source(pid: str, sid: str, source_service: SourceServiceDependency) -> SourceOut:
    return source_service.get_for_project(pid, sid)
