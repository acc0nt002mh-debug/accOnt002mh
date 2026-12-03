from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any, NoReturn, Protocol

from app.core.actors import Actor, AuditAction
from app.core.clock import Clock, SystemClock, utc_timestamp
from app.core.cursor import CursorPosition, decode_cursor, encode_cursor
from app.core.errors import DomainError
from app.core.ids import new_ulid
from app.core.names import normalize_project_name, project_name_key
from app.projects.models import (
    ProjectCreate,
    ProjectListQuery,
    ProjectOut,
    ProjectPage,
    ProjectPatch,
    ProjectStatus,
    WorkflowOut,
)
from app.projects.repository import ProjectRepository
from app.projects.workflow import (
    ActiveWorkProvider,
    NoActiveWorkProvider,
    ProjectCountsProvider,
    StageStatusProvider,
    WorkflowAggregator,
    ZeroProjectCountsProvider,
)

_LOGGER = logging.getLogger("xagenticdb")


class UnitOfWorkProvider(Protocol):
    def unit_of_work(
        self,
        *,
        write: bool = True,
    ) -> AbstractContextManager[sqlite3.Connection]: ...


class AuditAppender(Protocol):
    def append(
        self,
        connection: sqlite3.Connection,
        actor: Actor,
        action: AuditAction,
        object_type: str,
        object_id: str,
        *,
        project_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> Any: ...


def _sqlite_domain_error(error: sqlite3.Error) -> DomainError | None:
    code = getattr(error, "sqlite_errorcode", None)
    if not isinstance(code, int):
        return None
    primary_code = code & 0xFF
    if primary_code == sqlite3.SQLITE_BUSY:
        return DomainError(
            "DATABASE_BUSY",
            "The database is temporarily busy. Retry the request.",
            status_code=503,
            retryable=True,
        )
    if primary_code == sqlite3.SQLITE_LOCKED:
        _LOGGER.error("SQLite returned SQLITE_LOCKED (error code=%s).", code)
        return DomainError(
            "INTERNAL_ERROR",
            "The backend encountered an internal error.",
            status_code=500,
        )
    return None


def _raise_sqlite_error(error: sqlite3.Error) -> NoReturn:
    mapped = _sqlite_domain_error(error)
    if mapped is not None:
        raise mapped from error
    raise error


def _invalid_name_error() -> DomainError:
    return DomainError(
        "VALIDATION_ERROR",
        "The project name is invalid.",
        status_code=422,
        errors=[
            {
                "loc": ["body", "name"],
                "code": "INVALID_PROJECT_NAME",
                "message": "Enter a name with 1 to 120 characters and no control characters.",
            }
        ],
    )


def _name_taken_error() -> DomainError:
    return DomainError(
        "PROJECT_NAME_TAKEN",
        "An active project already uses this name.",
        status_code=409,
    )


class ProjectService:
    def __init__(
        self,
        database: UnitOfWorkProvider,
        audit: AuditAppender,
        *,
        clock: Clock | None = None,
        id_generator: Callable[[], str] = new_ulid,
        repository: ProjectRepository | None = None,
        counts_provider: ProjectCountsProvider | None = None,
        active_work_provider: ActiveWorkProvider | None = None,
        stage_providers: tuple[StageStatusProvider, ...] = (),
    ) -> None:
        self.database = database
        self.audit = audit
        self.clock = clock or SystemClock()
        self.id_generator = id_generator
        self.repository = repository or ProjectRepository()
        self.counts_provider = counts_provider or ZeroProjectCountsProvider()
        self.active_work_provider = active_work_provider or NoActiveWorkProvider()
        self.workflow_aggregator = WorkflowAggregator(stage_providers)

    def create(self, command: ProjectCreate, actor: Actor) -> ProjectOut:
        try:
            name = normalize_project_name(command.name)
            name_key = project_name_key(name)
        except (TypeError, ValueError):
            raise _invalid_name_error() from None
        project_id = self.id_generator()
        timestamp = utc_timestamp(self.clock.now())
        try:
            with self.database.unit_of_work() as connection:
                if self.repository.active_name_exists(connection, name_key):
                    raise _name_taken_error()
                self.repository.insert(
                    connection,
                    project_id=project_id,
                    name=name,
                    description=command.description,
                    name_key=name_key,
                    timestamp=timestamp,
                )
                self.audit.append(
                    connection,
                    actor,
                    "project.created",
                    "project",
                    project_id,
                    project_id=project_id,
                    details={"project_id": project_id},
                )
                row = self.repository.get(connection, project_id)
                if row is None:
                    raise RuntimeError("Created project could not be read in its transaction.")
                return self._to_output(row)
        except sqlite3.Error as error:
            if isinstance(error, sqlite3.IntegrityError) and "projects.name_key" in str(error):
                raise _name_taken_error() from error
            _raise_sqlite_error(error)

    def get(self, project_id: str) -> ProjectOut:
        try:
            with self.database.unit_of_work(write=False) as connection:
                row = self.repository.get(connection, project_id)
                if row is None:
                    raise DomainError(
                        "PROJECT_NOT_FOUND",
                        "The requested project was not found.",
                        status_code=404,
                    )
                return self._to_output(row)
        except sqlite3.Error as error:
            _raise_sqlite_error(error)

    def list(self, query: ProjectListQuery | None = None) -> ProjectPage:
        params = query or ProjectListQuery()
        if len(params.sort) > 1:
            raise DomainError(
                "SORT_NOT_ALLOWED",
                "Project lists accept one explicit sort field.",
                status_code=422,
            )
        if params.sort:
            sort_field = params.sort[0].field
            direction = params.sort[0].direction
        else:
            sort_field = "created_at"
            direction = "desc"
        position: CursorPosition | None = None
        if params.cursor is not None:
            position = decode_cursor(
                params.cursor,
                sort_field=sort_field,
                direction=direction,
                status=params.status,
            )
        try:
            with self.database.unit_of_work(write=False) as connection:
                rows = list(
                    self.repository.list_page(
                        connection,
                        status=params.status,
                        sort_field=sort_field,
                        direction=direction,
                        limit=params.limit + 1,
                        position=position,
                    )
                )
                has_next = len(rows) > params.limit
                page_rows = rows[: params.limit]
                items = tuple(self._to_output(row) for row in page_rows)
                next_cursor = None
                if has_next and page_rows:
                    column = "name_key" if sort_field == "name" else sort_field
                    next_cursor = encode_cursor(
                        sort_value=str(page_rows[-1][column]),
                        last_id=str(page_rows[-1]["id"]),
                        sort_field=sort_field,
                        direction=direction,
                        status=params.status,
                    )
                return ProjectPage(items=items, next_cursor=next_cursor, limit=params.limit)
        except sqlite3.Error as error:
            _raise_sqlite_error(error)

    def update(
        self,
        project_id: str,
        command: ProjectPatch,
        actor: Actor,
    ) -> ProjectOut:
        supplied = command.model_fields_set
        if "name" in supplied and command.name is None:
            raise _invalid_name_error()
        if "status" in supplied and command.status is None:
            raise DomainError(
                "VALIDATION_ERROR",
                "The project status is invalid.",
                status_code=422,
            )
        try:
            with self.database.unit_of_work() as connection:
                row = self.repository.get(connection, project_id)
                if row is None:
                    raise DomainError(
                        "PROJECT_NOT_FOUND",
                        "The requested project was not found.",
                        status_code=404,
                    )

                name = str(row["name"])
                name_key = str(row["name_key"])
                description = row["description"]
                status: ProjectStatus = row["status"]
                if "name" in supplied:
                    try:
                        name = normalize_project_name(command.name or "")
                        name_key = project_name_key(name)
                    except (TypeError, ValueError):
                        raise _invalid_name_error() from None
                if "description" in supplied:
                    description = command.description
                requested_status = command.status if "status" in supplied else status
                if requested_status is None:
                    raise DomainError(
                        "VALIDATION_ERROR",
                        "The project status is invalid.",
                        status_code=422,
                    )

                name_changed = name != row["name"] or name_key != row["name_key"]
                description_changed = description != row["description"]
                status_changed = requested_status != status
                if not name_changed and not description_changed and not status_changed:
                    return self._to_output(row)

                action: AuditAction = "project.updated"
                if status_changed and requested_status == "archived":
                    if self.active_work_provider.has_active_work(project_id):
                        raise DomainError(
                            "PROJECT_HAS_ACTIVE_JOBS",
                            "The project has active work and cannot be archived yet.",
                            status_code=409,
                        )
                    action = "project.archived"
                elif status_changed and requested_status == "active":
                    action = "project.unarchived"

                if requested_status == "active" and (name_changed or status == "archived"):
                    if self.repository.active_name_exists(
                        connection,
                        name_key,
                        excluding_id=project_id,
                    ):
                        raise _name_taken_error()

                updated_at = utc_timestamp(self.clock.now())
                try:
                    self.repository.update(
                        connection,
                        project_id=project_id,
                        name=name,
                        description=description,
                        name_key=name_key,
                        status=requested_status,
                        updated_at=updated_at,
                    )
                except sqlite3.IntegrityError as error:
                    if "projects.name_key" in str(error):
                        raise _name_taken_error() from error
                    raise
                self.audit.append(
                    connection,
                    actor,
                    action,
                    "project",
                    project_id,
                    project_id=project_id,
                    details={"project_id": project_id},
                )
                updated = self.repository.get(connection, project_id)
                if updated is None:
                    raise RuntimeError("Updated project could not be read in its transaction.")
                return self._to_output(updated)
        except sqlite3.Error as error:
            _raise_sqlite_error(error)

    def require_active(self, project_id: str) -> ProjectOut:
        project = self.get(project_id)
        if project.status != "active":
            raise DomainError(
                "PROJECT_ARCHIVED",
                "The archived project is read-only.",
                status_code=409,
            )
        return project

    def workflow(self, project_id: str) -> WorkflowOut:
        self.get(project_id)
        return self.workflow_aggregator.build(project_id)

    def _to_output(self, row: sqlite3.Row) -> ProjectOut:
        return ProjectOut(
            id=str(row["id"]),
            name=str(row["name"]),
            description=row["description"],
            status=row["status"],
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            counts=self.counts_provider.counts_for_project(str(row["id"])),
        )
