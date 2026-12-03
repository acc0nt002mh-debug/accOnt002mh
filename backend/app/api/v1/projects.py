from __future__ import annotations

from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import ValidationError
from starlette.responses import Response

from app.api.v1.deps import (
    get_database,
    get_idempotency_store,
    get_project_service,
)
from app.api.v1.idempotency import create_project_idempotently
from app.api.v1.response_docs import (
    IDEMPOTENT_REPLAY_HEADER,
    problem_responses,
    success_response,
)
from app.core.actors import Actor
from app.core.errors import DomainError
from app.idempotency.store import (
    IdempotencyStore,
    validate_idempotency_key,
)
from app.projects.models import (
    ProjectCreate,
    ProjectListQuery,
    ProjectOut,
    ProjectPage,
    ProjectPatch,
    ProjectSort,
    ProjectStatus,
    WorkflowOut,
)
from app.projects.service import ProjectService
from app.storage.sqlite import Database

router = APIRouter(prefix="/projects")

ProjectServiceDependency = Annotated[ProjectService, Depends(get_project_service)]
DatabaseDependency = Annotated[Database, Depends(get_database)]
IdempotencyStoreDependency = Annotated[IdempotencyStore, Depends(get_idempotency_store)]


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


def _project_list_query(
    sort_values: list[str] | None,
    status: ProjectStatus,
    limit: int,
    cursor: str | None,
) -> ProjectListQuery:
    sort_parts = [part for value in sort_values or [] for part in value.split(",")]
    if len(sort_parts) > 1:
        raise DomainError(
            "SORT_NOT_ALLOWED",
            "Project lists accept one explicit sort field.",
            status_code=422,
        )

    sorts: tuple[ProjectSort, ...] = ()
    if sort_parts:
        field, separator, direction = sort_parts[0].partition(":")
        if not separator or not field or not direction:
            raise _field_error(
                ["query", "sort"],
                "INVALID_SORT",
                "The sort value is invalid.",
            )
        if field not in {"created_at", "name", "updated_at"}:
            raise _field_error(
                ["query", "sort"],
                "UNSUPPORTED_SORT_FIELD",
                "The requested project sort field is not supported.",
            )
        if direction not in {"asc", "desc"}:
            raise _field_error(
                ["query", "sort"],
                "INVALID_SORT_DIRECTION",
                "The sort direction must be asc or desc.",
            )
        try:
            sorts = (ProjectSort(field=cast(Any, field), direction=cast(Any, direction)),)
        except ValidationError:
            raise _field_error(
                ["query", "sort"],
                "INVALID_SORT",
                "The sort value is invalid.",
            ) from None

    return ProjectListQuery(status=status, sort=sorts, limit=limit, cursor=cursor)


_COMMON_GUARD_ERRORS = {
    403: "Origin, fetch metadata, or client-header validation failed.",
    421: "The request host is not allowed.",
    500: "The backend encountered an internal error.",
}


@router.post(
    "",
    status_code=201,
    response_model=ProjectOut,
    operation_id="create_project",
    responses={
        **problem_responses(
            {
                **_COMMON_GUARD_ERRORS,
                409: "An active Project already uses the requested name.",
                422: "The request is invalid or an idempotency key was reused.",
                503: "The database is busy; retry the request.",
            }
        ),
        201: success_response(
            "Project created.",
            extra_headers=IDEMPOTENT_REPLAY_HEADER,
        ),
    },
)
def create_project(
    request: Request,
    command: ProjectCreate,
    project_service: ProjectServiceDependency,
    database: DatabaseDependency,
    idempotency_store: IdempotencyStoreDependency,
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
) -> Response:
    if _duplicate_idempotency_header(request):
        raise _field_error(
            ["header", "Idempotency-Key"],
            "DUPLICATE_HEADER",
            "Provide at most one Idempotency-Key header.",
        )
    checked_key = validate_idempotency_key(idempotency_key) if idempotency_key is not None else None
    return create_project_idempotently(
        database,
        project_service,
        idempotency_store,
        key=checked_key,
        method=request.method,
        path=request.url.path,
        request_body=command.model_dump(mode="json", exclude_unset=True),
        command=command,
        actor=Actor(),
    )


@router.get(
    "",
    response_model=ProjectPage,
    operation_id="list_projects",
    openapi_extra={"x-xadb-read-only": True},
    responses={
        **problem_responses(
            {
                **_COMMON_GUARD_ERRORS,
                400: "The cursor is invalid for this project list.",
                422: "The project query is invalid or its sort is unsupported.",
                503: "The database is busy; retry the request.",
            }
        ),
        200: success_response("Project page returned."),
    },
)
def list_projects(
    request: Request,
    project_service: ProjectServiceDependency,
    status: Annotated[ProjectStatus, Query()] = "active",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = Query(default=None),
    sort: Annotated[
        str | None,
        Query(
            description=(
                "One explicit sort value in field:direction form. Repeated or comma-separated "
                "values are rejected with SORT_NOT_ALLOWED."
            )
        ),
    ] = None,
) -> ProjectPage:
    sort_values = request.query_params.getlist("sort")
    if len(sort_values) == 1 and sort is not None:
        sort_values = [sort]
    query = _project_list_query(sort_values, status, limit, cursor)
    return project_service.list(query)


@router.get(
    "/{pid}",
    response_model=ProjectOut,
    operation_id="get_project",
    openapi_extra={"x-xadb-read-only": True},
    responses={
        **problem_responses(
            {
                **_COMMON_GUARD_ERRORS,
                404: "The Project was not found.",
                422: "The request is invalid.",
                503: "The database is busy; retry the request.",
            }
        ),
        200: success_response("Project returned."),
    },
)
def get_project(
    pid: str,
    project_service: ProjectServiceDependency,
) -> ProjectOut:
    return project_service.get(pid)


@router.patch(
    "/{pid}",
    response_model=ProjectOut,
    operation_id="patch_project",
    responses={
        **problem_responses(
            {
                **_COMMON_GUARD_ERRORS,
                404: "The Project was not found.",
                409: "The requested lifecycle transition conflicts with current state.",
                422: "The Project patch is invalid.",
                503: "The database is busy; retry the request.",
            }
        ),
        200: success_response("Project updated."),
    },
)
def patch_project(
    pid: str,
    command: ProjectPatch,
    project_service: ProjectServiceDependency,
) -> ProjectOut:
    return project_service.update(pid, command, Actor())


@router.get(
    "/{pid}/workflow",
    response_model=WorkflowOut,
    operation_id="get_project_workflow",
    openapi_extra={"x-xadb-read-only": True},
    responses={
        **problem_responses(
            {
                **_COMMON_GUARD_ERRORS,
                404: "The Project was not found.",
                422: "The request is invalid.",
                503: "The database is busy; retry the request.",
            }
        ),
        200: success_response("Project workflow returned."),
    },
)
def get_project_workflow(
    pid: str,
    project_service: ProjectServiceDependency,
) -> WorkflowOut:
    return project_service.workflow(pid)
