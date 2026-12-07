from __future__ import annotations

from app.projects.service import ProjectService
from app.storage.sqlite import Database

WRITE_HEADERS = {
    "Origin": "http://localhost:5173",
    "X-XADB-Client": "web",
}


def _create(client, name: str):
    response = client.post(
        "/api/v1/projects",
        headers=WRITE_HEADERS,
        json={"name": name},
    )
    assert response.status_code == 201
    return response.json()


def test_archive_restore_and_same_status_noop_preserve_audit_and_timestamp(api_context) -> None:
    app, client = api_context
    project = _create(client, "Lifecycle")
    database: Database = app.state.database

    archived = client.patch(
        f"/api/v1/projects/{project['id']}",
        headers=WRITE_HEADERS,
        json={"status": "archived"},
    )
    assert archived.status_code == 200
    assert archived.json()["status"] == "archived"
    archive_timestamp = archived.json()["updated_at"]
    with database.connection() as connection:
        after_archive = connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0]

    same_state = client.patch(
        f"/api/v1/projects/{project['id']}",
        headers=WRITE_HEADERS,
        json={"status": "archived"},
    )
    assert same_state.status_code == 200
    assert same_state.json()["updated_at"] == archive_timestamp
    with database.connection() as connection:
        after_noop = connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0]
    assert after_noop == after_archive

    restored = client.patch(
        f"/api/v1/projects/{project['id']}",
        headers=WRITE_HEADERS,
        json={"status": "active"},
    )
    assert restored.status_code == 200
    assert restored.json()["status"] == "active"
    with database.connection() as connection:
        actions = [
            row["action"]
            for row in connection.execute("SELECT action FROM audit_events ORDER BY seq").fetchall()
        ]
    assert actions == ["project.created", "project.archived", "project.unarchived"]


def test_restore_active_name_conflict_is_problem_json_and_atomic(api_context) -> None:
    app, client = api_context
    project = _create(client, "Restore conflict")
    assert (
        client.patch(
            f"/api/v1/projects/{project['id']}",
            headers=WRITE_HEADERS,
            json={"status": "archived"},
        ).status_code
        == 200
    )
    replacement = _create(client, "restore CONFLICT")
    database: Database = app.state.database
    with database.connection() as connection:
        before = connection.execute(
            "SELECT id, status, updated_at FROM projects ORDER BY id"
        ).fetchall()
        audit_count = connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0]

    response = client.patch(
        f"/api/v1/projects/{project['id']}",
        headers=WRITE_HEADERS,
        json={"status": "active"},
    )

    assert response.status_code == 409
    assert response.json()["code"] == "PROJECT_NAME_TAKEN"
    with database.connection() as connection:
        after = connection.execute(
            "SELECT id, status, updated_at FROM projects ORDER BY id"
        ).fetchall()
        assert [tuple(row) for row in after] == [tuple(row) for row in before]
        assert connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == audit_count
    assert replacement["status"] == "active"


def test_renaming_project_preserves_immutable_id(api_context) -> None:
    _app, client = api_context
    project = _create(client, "Before rename")

    response = client.patch(
        f"/api/v1/projects/{project['id']}",
        headers=WRITE_HEADERS,
        json={"name": "After rename"},
    )

    assert response.status_code == 200
    assert response.json()["id"] == project["id"]
    resolved = client.get(f"/api/v1/projects/{project['id']}")
    assert resolved.status_code == 200
    assert resolved.json()["id"] == project["id"]
    assert resolved.json()["name"] == "After rename"


def test_active_work_provider_can_block_archive(api_context) -> None:
    app, client = api_context
    project = _create(client, "Has work")
    app.state.project_service = ProjectService(
        app.state.database,
        app.state.audit_service,
        active_work_provider=_ActiveWork(),
    )

    response = client.patch(
        f"/api/v1/projects/{project['id']}",
        headers=WRITE_HEADERS,
        json={"status": "archived"},
    )

    assert response.status_code == 409
    assert response.json()["code"] == "PROJECT_HAS_ACTIVE_JOBS"
    with app.state.database.connection() as connection:
        row = connection.execute(
            "SELECT status FROM projects WHERE id = ?",
            (project["id"],),
        ).fetchone()
        assert row["status"] == "active"


class _ActiveWork:
    def has_active_work(self, connection, project_id: str) -> bool:
        assert connection.in_transaction
        del project_id
        return True
