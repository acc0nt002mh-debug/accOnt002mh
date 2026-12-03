from __future__ import annotations

import sqlite3

from starlette.responses import JSONResponse, Response

from app.core.actors import Actor
from app.core.sqlite_errors import raise_sqlite_error
from app.idempotency.store import IdempotencyStore
from app.projects.models import ProjectCreate
from app.projects.service import ProjectService
from app.storage.sqlite import Database


def create_project_idempotently(
    database: Database,
    project_service: ProjectService,
    idempotency_store: IdempotencyStore,
    *,
    key: str | None,
    method: str,
    path: str,
    request_body: dict[str, object],
    command: ProjectCreate,
    actor: Actor,
) -> Response:
    try:
        with database.unit_of_work() as connection:
            record = idempotency_store.lookup(
                connection,
                key=key,
                method=method,
                path=path,
                request_body=request_body,
            )
            if record is not None:
                return Response(
                    content=record.response_body.encode("utf-8"),
                    status_code=record.response_status,
                    headers={"Idempotent-Replay": "true"},
                    media_type="application/json",
                )

            project = project_service.create_in_transaction(connection, command, actor)
            response = JSONResponse(
                status_code=201,
                content=project.model_dump(mode="json"),
                media_type="application/json",
            )
            if key is not None:
                idempotency_store.remember(
                    connection,
                    key=key,
                    method=method,
                    path=path,
                    request_body=request_body,
                    response_status=response.status_code,
                    response_body=bytes(response.body).decode("utf-8"),
                )
            return response
    except sqlite3.Error as error:
        raise_sqlite_error(error)
