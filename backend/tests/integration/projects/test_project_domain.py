from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from typing import Any

import pytest
from pydantic import ValidationError

from app.audit.service import AuditService
from app.core.actors import Actor
from app.core.errors import DomainError
from app.projects.models import (
    ProjectCreate,
    ProjectListQuery,
    ProjectPatch,
    ProjectSort,
    WorkflowStageState,
)
from app.projects.service import ProjectService
from app.projects.workflow import WorkflowStage
from app.storage.sqlite import Database

_ACTOR = Actor(kind="user", ref="owner-1")
_OTHER_ACTOR = Actor(kind="system")


def _service(
    database: Database,
    *,
    frozen_clock: Any | None = None,
    id_generator: Any | None = None,
    audit: Any | None = None,
    active_work_provider: Any | None = None,
    stage_providers: tuple[Any, ...] = (),
) -> ProjectService:
    options: dict[str, Any] = {}
    if frozen_clock is not None:
        options["clock"] = frozen_clock
    if id_generator is not None:
        options["id_generator"] = id_generator
    if active_work_provider is not None:
        options["active_work_provider"] = active_work_provider
    if stage_providers:
        options["stage_providers"] = stage_providers
    return ProjectService(
        database,
        audit or AuditService(clock=frozen_clock),
        **options,
    )


def _audit_rows(database: Database) -> list[tuple[Any, ...]]:
    with database.connection() as connection:
        return [
            tuple(row)
            for row in connection.execute(
                "SELECT seq, action, object_type, object_id, project_id, details, prev_hash, hash "
                "FROM audit_events ORDER BY seq"
            ).fetchall()
        ]


def test_create_normalizes_name_and_returns_zero_counts(
    database: Database,
    frozen_clock: Any,
) -> None:
    project = _service(database, frozen_clock=frozen_clock).create(
        ProjectCreate(name="  e\u0301  ", description="summary"),
        _ACTOR,
    )

    assert project.name == "é"
    assert project.description == "summary"
    assert project.status == "active"
    assert project.counts.model_dump() == {
        "sources": 0,
        "datasets": 0,
        "valid_versions": 0,
    }
    with database.connection() as connection:
        stored = connection.execute(
            "SELECT name, name_key FROM projects WHERE id = ?",
            (project.id,),
        ).fetchone()
        assert tuple(stored) == ("é", "é")
        assert AuditService().verify_chain(connection).ok
    assert "name_key" not in project.model_dump()
    assert _audit_rows(database)[0][1] == "project.created"


def test_create_in_transaction_uses_and_rolls_back_with_caller_uow(
    database: Database,
    frozen_clock: Any,
) -> None:
    service = _service(database, frozen_clock=frozen_clock)
    with pytest.raises(RuntimeError, match="force outer rollback"):
        with database.unit_of_work() as connection:
            created = service.create_in_transaction(
                connection,
                ProjectCreate(name="Transaction-owned"),
                _ACTOR,
            )
            assert created.name == "Transaction-owned"
            assert connection.in_transaction
            raise RuntimeError("force outer rollback")

    with database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 0


def test_create_in_transaction_requires_an_open_transaction(database: Database) -> None:
    service = _service(database)

    with database.connection() as connection:
        with pytest.raises(RuntimeError, match="caller's open transaction"):
            service.create_in_transaction(
                connection,
                ProjectCreate(name="No transaction"),
                _ACTOR,
            )


def test_equivalent_unicode_names_have_one_database_authoritative_winner(
    database: Database,
    frozen_clock: Any,
) -> None:
    service = _service(database, frozen_clock=frozen_clock)
    names = ["Straße", "STRASSE", "strasse", "Strasse"]
    barrier = Barrier(len(names))

    def create(name: str) -> str:
        barrier.wait(timeout=10)
        try:
            service.create(ProjectCreate(name=name), _ACTOR)
            return "created"
        except DomainError as error:
            if error.code == "PROJECT_NAME_TAKEN":
                return "taken"
            raise

    with ThreadPoolExecutor(max_workers=len(names)) as pool:
        results = list(pool.map(create, names))

    assert results.count("created") == 1
    assert results.count("taken") == 3
    with database.connection() as connection:
        assert (
            connection.execute("SELECT COUNT(*) FROM projects WHERE status = 'active'").fetchone()[
                0
            ]
            == 1
        )
        assert connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 1
        assert AuditService().verify_chain(connection).ok


@pytest.mark.parametrize("name", ["", "  ", "bad\x00name", "x" * 121])
def test_project_create_rejects_invalid_names_without_echoing_input(
    database: Database,
    name: str,
) -> None:
    with pytest.raises(DomainError) as error:
        _service(database).create(ProjectCreate(name=name), _ACTOR)
    assert error.value.code == "VALIDATION_ERROR"
    assert not name or name not in error.value.detail


def test_archived_name_is_available_and_restore_conflict_is_atomic(
    database: Database,
    frozen_clock: Any,
    sequential_ids: Any,
) -> None:
    service = _service(
        database,
        frozen_clock=frozen_clock,
        id_generator=sequential_ids,
    )
    first = service.create(ProjectCreate(name="Shared name"), _ACTOR)
    archived = service.update(first.id, ProjectPatch(status="archived"), _ACTOR)
    second = service.create(ProjectCreate(name=" shared name "), _ACTOR)
    before = len(_audit_rows(database))

    with pytest.raises(DomainError) as error:
        service.update(first.id, ProjectPatch(status="active"), _ACTOR)

    assert error.value.code == "PROJECT_NAME_TAKEN"
    assert service.get(first.id).status == "archived"
    assert service.get(second.id).status == "active"
    assert archived.status == "archived"
    assert len(_audit_rows(database)) == before


def test_archive_restore_only_change_project_lifecycle_and_append_two_audit_rows(
    database: Database,
    frozen_clock: Any,
    sequential_ids: Any,
) -> None:
    service = _service(
        database,
        frozen_clock=frozen_clock,
        id_generator=sequential_ids,
    )
    project = service.create(
        ProjectCreate(name="Preserved project", description="keep this"),
        _ACTOR,
    )
    source_id = sequential_ids()
    with database.unit_of_work() as connection:
        connection.execute(
            """
            INSERT INTO source_files(
                id, project_id, original_name, detected_format, imported_via,
                status, created_at
            ) VALUES (?, ?, 'source.csv', 'csv', 'upload', 'receiving', ?)
            """,
            (source_id, project.id, project.created_at),
        )
        connection.execute(
            """
            INSERT INTO idempotency_records(
                "key", method, path, request_hash, response_status,
                response_body, created_at, expires_at
            ) VALUES ('seed', 'POST', '/api/v1/projects', ?, 201, '{}', ?, ?)
            """,
            ("a" * 64, project.created_at, "2026-12-04T00:00:00.000000Z"),
        )

    with database.connection() as connection:
        project_before = tuple(
            connection.execute("SELECT * FROM projects WHERE id = ?", (project.id,)).fetchone()
        )
        source_before = tuple(
            connection.execute("SELECT * FROM source_files WHERE id = ?", (source_id,)).fetchone()
        )
        idem_before = tuple(connection.execute("SELECT * FROM idempotency_records").fetchone())
    audit_before = _audit_rows(database)

    frozen_clock.advance(timedelta(seconds=1))
    archived = service.update(project.id, ProjectPatch(status="archived"), _ACTOR)
    frozen_clock.advance(timedelta(seconds=1))
    restored = service.update(project.id, ProjectPatch(status="active"), _ACTOR)

    with database.connection() as connection:
        project_after = tuple(
            connection.execute("SELECT * FROM projects WHERE id = ?", (project.id,)).fetchone()
        )
        source_after = tuple(
            connection.execute("SELECT * FROM source_files WHERE id = ?", (source_id,)).fetchone()
        )
        idem_after = tuple(connection.execute("SELECT * FROM idempotency_records").fetchone())
        assert AuditService().verify_chain(connection).ok

    assert archived.status == "archived"
    assert restored.status == "active"
    assert project_after[0:5] == project_before[0:5]
    assert project_after[5] == project_before[5]
    assert project_after[6] > project_before[6]
    assert source_after == source_before
    assert idem_after == idem_before
    new_events = _audit_rows(database)[len(audit_before) :]
    assert [row[1] for row in new_events] == ["project.archived", "project.unarchived"]


def test_noop_archive_and_restore_do_not_write_or_append_audit(
    database: Database,
    frozen_clock: Any,
) -> None:
    service = _service(database, frozen_clock=frozen_clock)
    project = service.create(ProjectCreate(name="No-op"), _ACTOR)
    audit_count = len(_audit_rows(database))

    same = service.update(project.id, ProjectPatch(status="active"), _ACTOR)
    assert same.updated_at == project.updated_at
    assert len(_audit_rows(database)) == audit_count

    archived = service.update(project.id, ProjectPatch(status="archived"), _ACTOR)
    audit_count = len(_audit_rows(database))
    repeated = service.update(project.id, ProjectPatch(status="archived"), _ACTOR)
    assert repeated.updated_at == archived.updated_at
    assert len(_audit_rows(database)) == audit_count


def test_archive_is_blocked_when_active_work_provider_reports_work(
    database: Database,
    frozen_clock: Any,
) -> None:
    class BusyProvider:
        def has_active_work(self, connection: sqlite3.Connection, project_id: str) -> bool:
            assert connection.in_transaction
            assert project_id
            return True

    service = _service(
        database,
        frozen_clock=frozen_clock,
        active_work_provider=BusyProvider(),
    )
    project = service.create(ProjectCreate(name="Busy"), _ACTOR)
    before = len(_audit_rows(database))

    with pytest.raises(DomainError) as error:
        service.update(project.id, ProjectPatch(status="archived"), _ACTOR)

    assert error.value.code == "PROJECT_HAS_ACTIVE_JOBS"
    assert service.get(project.id).status == "active"
    assert len(_audit_rows(database)) == before


def test_require_active_rejects_archived_project(database: Database) -> None:
    service = _service(database)
    project = service.create(ProjectCreate(name="Archived"), _ACTOR)
    service.update(project.id, ProjectPatch(status="archived"), _ACTOR)

    with pytest.raises(DomainError) as error:
        service.require_active(project.id)

    assert error.value.code == "PROJECT_ARCHIVED"


def test_update_normalizes_name_clears_description_and_audits_once(
    database: Database,
    frozen_clock: Any,
) -> None:
    service = _service(database, frozen_clock=frozen_clock)
    project = service.create(ProjectCreate(name="Original", description="details"), _ACTOR)
    frozen_clock.advance(timedelta(seconds=1))

    updated = service.update(
        project.id,
        ProjectPatch(name="  E\u0301  ", description=None),
        _ACTOR,
    )

    assert updated.name == "É"
    assert updated.description is None
    assert len(_audit_rows(database)) == 2
    assert _audit_rows(database)[-1][1] == "project.updated"


def test_workflow_aggregator_defaults_every_stage_to_not_started(
    database: Database,
) -> None:
    service = _service(database)
    project = service.create(ProjectCreate(name="Workflow"), _ACTOR)

    workflow = service.workflow(project.id)

    assert [stage.status for stage in workflow.stages] == ["not_started"] * 6
    assert workflow.next_stage == "intake"


def test_workflow_aggregates_fake_provider_without_sibling_imports(
    database: Database,
) -> None:
    class FakeProvider:
        def stage_status(
            self,
            project_id: str,
        ) -> dict[WorkflowStage, WorkflowStageState]:
            return {
                "intake": WorkflowStageState(status="done", detail_counts={"sources": 2}),
                "canonical": WorkflowStageState(status="running"),
            }

    service = _service(database, stage_providers=(FakeProvider(),))
    project = service.create(ProjectCreate(name="Workflow provider"), _ACTOR)

    workflow = service.workflow(project.id)

    assert workflow.stages[0].status == "done"
    assert workflow.stages[0].detail_counts == {"sources": 2}
    assert workflow.stages[1].status == "running"
    assert workflow.next_stage == "canonical"


def test_project_list_cursor_walk_has_no_tie_skips_or_duplicates(
    database: Database,
    frozen_clock: Any,
    sequential_ids: Any,
) -> None:
    service = _service(
        database,
        frozen_clock=frozen_clock,
        id_generator=sequential_ids,
    )
    created = [service.create(ProjectCreate(name=f"Project {index}"), _ACTOR) for index in range(5)]
    query = ProjectListQuery(limit=2)
    seen: list[str] = []
    while True:
        page = service.list(query)
        seen.extend(project.id for project in page.items)
        if page.next_cursor is None:
            break
        query = ProjectListQuery(limit=2, cursor=page.next_cursor)

    assert seen == [project.id for project in created]
    assert len(set(seen)) == 5


def test_project_list_orders_requested_direction_with_id_ascending_ties(
    database: Database,
    frozen_clock: Any,
    sequential_ids: Any,
) -> None:
    service = _service(
        database,
        frozen_clock=frozen_clock,
        id_generator=sequential_ids,
    )
    projects = [
        service.create(ProjectCreate(name=f"Project {index}"), _ACTOR) for index in range(2)
    ]
    frozen_clock.advance(timedelta(seconds=1))
    projects.append(service.create(ProjectCreate(name="Project 2"), _ACTOR))
    frozen_clock.advance(timedelta(seconds=1))
    projects.append(service.create(ProjectCreate(name="Project 3"), _ACTOR))

    default_page = service.list(ProjectListQuery(limit=10))
    ascending = service.list(
        ProjectListQuery(
            sort=(ProjectSort(field="created_at", direction="asc"),),
            limit=10,
        )
    )
    descending = service.list(
        ProjectListQuery(
            sort=(ProjectSort(field="created_at", direction="desc"),),
            limit=10,
        )
    )

    assert [project.id for project in default_page.items] == [
        projects[3].id,
        projects[2].id,
        projects[0].id,
        projects[1].id,
    ]
    assert [project.id for project in ascending.items] == [project.id for project in projects]
    assert [project.id for project in descending.items] == [
        projects[3].id,
        projects[2].id,
        projects[0].id,
        projects[1].id,
    ]


def test_project_list_name_order_uses_name_key_and_d065_rejects_multiple_sort_fields(
    database: Database,
    sequential_ids: Any,
) -> None:
    service = _service(database, id_generator=sequential_ids)
    service.create(ProjectCreate(name="zebra"), _ACTOR)
    service.create(ProjectCreate(name="Éclair"), _ACTOR)
    service.create(ProjectCreate(name="alpha"), _ACTOR)

    page = service.list(
        ProjectListQuery(
            sort=(ProjectSort(field="name", direction="asc"),),
            limit=10,
        )
    )
    assert [project.name for project in page.items] == ["alpha", "zebra", "Éclair"]

    with pytest.raises(DomainError) as error:
        service.list(
            ProjectListQuery(
                sort=(
                    ProjectSort(field="name", direction="asc"),
                    ProjectSort(field="created_at", direction="desc"),
                )
            )
        )
    assert error.value.code == "SORT_NOT_ALLOWED"
    assert error.value.status_code == 422


def test_cursor_cannot_be_reused_for_another_status_or_order(
    database: Database,
    sequential_ids: Any,
) -> None:
    service = _service(database, id_generator=sequential_ids)
    for index in range(3):
        service.create(ProjectCreate(name=f"Page {index}"), _ACTOR)
    first_page = service.list(ProjectListQuery(limit=1))
    assert first_page.next_cursor is not None

    with pytest.raises(DomainError) as error:
        service.list(
            ProjectListQuery(
                status="archived",
                limit=1,
                cursor=first_page.next_cursor,
            )
        )
    assert error.value.code == "CURSOR_INVALID"

    with pytest.raises(DomainError) as error:
        service.list(
            ProjectListQuery(
                sort=(ProjectSort(field="updated_at", direction="asc"),),
                limit=1,
                cursor=first_page.next_cursor,
            )
        )
    assert error.value.code == "CURSOR_INVALID"


def test_empty_archived_project_list_and_limit_validation(
    database: Database,
) -> None:
    service = _service(database)

    assert service.list(ProjectListQuery(status="archived")).items == ()
    with pytest.raises(ValidationError):
        ProjectListQuery(limit=0)


def test_audit_failure_rolls_back_project_creation(database: Database) -> None:
    class FailingAudit:
        def append(self, *args: Any, **kwargs: Any) -> None:
            raise RuntimeError("audit failure")

    service = ProjectService(database, FailingAudit())

    with pytest.raises(RuntimeError, match="audit failure"):
        service.create(ProjectCreate(name="Atomic"), _OTHER_ACTOR)

    with database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 0


def test_missing_project_uses_safe_domain_error(database: Database) -> None:
    with pytest.raises(DomainError) as error:
        _service(database).get("missing-id")
    assert error.value.code == "PROJECT_NOT_FOUND"
    assert error.value.status_code == 404
