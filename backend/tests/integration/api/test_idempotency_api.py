from __future__ import annotations

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from app.storage.sqlite import Database

WRITE_HEADERS = {
    "Origin": "http://localhost:5173",
    "X-XADB-Client": "web",
}


def _post(client: TestClient, body: str, key: str):
    return client.post(
        "/api/v1/projects",
        headers={
            **WRITE_HEADERS,
            "Idempotency-Key": key,
            "Content-Type": "application/json",
        },
        content=body,
    )


def test_same_key_replays_identical_201_body_without_second_audit(api_context) -> None:
    app, client = api_context
    first_body = json.dumps({"name": "Canonical", "description": "same"})
    second_body = '{ "description" : "same", "name" : "Canonical" }'

    first = _post(client, first_body, "key-one")
    replay = _post(client, second_body, "key-one")

    assert first.status_code == replay.status_code == 201
    assert first.content == replay.content
    assert replay.headers["Idempotent-Replay"] == "true"
    assert first.headers["content-type"] == replay.headers["content-type"]
    database: Database = app.state.database
    with database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM idempotency_records").fetchone()[0] == 1


def test_fingerprint_preserves_omitted_vs_explicit_null(api_context) -> None:
    app, client = api_context
    first = _post(client, '{"name":"Null distinction"}', "presence-key")
    assert first.status_code == 201

    mismatch = _post(
        client,
        '{"name":"Null distinction","description":null}',
        "presence-key",
    )

    assert mismatch.status_code == 422
    assert mismatch.json()["code"] == "IDEMPOTENCY_KEY_REUSED"
    with app.state.database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM idempotency_records").fetchone()[0] == 1


def test_mismatched_live_key_does_not_change_rows(api_context) -> None:
    app, client = api_context
    assert _post(client, '{"name":"Original"}', "mismatch-key").status_code == 201
    with app.state.database.connection() as connection:
        before_projects = connection.execute(
            "SELECT id, name, status, created_at, updated_at FROM projects"
        ).fetchall()
        before_audit = connection.execute("SELECT seq, id, hash FROM audit_events").fetchall()

    response = _post(client, '{"name":"Different"}', "mismatch-key")

    assert response.status_code == 422
    assert response.json()["code"] == "IDEMPOTENCY_KEY_REUSED"
    with app.state.database.connection() as connection:
        after_projects = connection.execute(
            "SELECT id, name, status, created_at, updated_at FROM projects"
        ).fetchall()
        after_audit = connection.execute("SELECT seq, id, hash FROM audit_events").fetchall()
        assert [tuple(row) for row in after_projects] == [tuple(row) for row in before_projects]
        assert [tuple(row) for row in after_audit] == [tuple(row) for row in before_audit]


@pytest.mark.parametrize("key", ["", "x" * 129])
def test_invalid_idempotency_keys_return_validation_error(api_context, key: str) -> None:
    _app, client = api_context

    response = client.post(
        "/api/v1/projects",
        headers={**WRITE_HEADERS, "Idempotency-Key": key},
        json={"name": "Bad key"},
    )

    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_non_ascii_idempotency_key_bytes_return_validation_error(api_context) -> None:
    _app, client = api_context

    response = client.post(
        "/api/v1/projects",
        headers=[
            (b"origin", b"http://localhost:5173"),
            (b"x-xadb-client", b"web"),
            (b"idempotency-key", b"\xe9"),
            (b"content-type", b"application/json"),
        ],
        content=b'{"name":"Non-ASCII key"}',
    )

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_key_length_boundaries_and_non_printable_ascii_are_preserved(api_context) -> None:
    app, client = api_context
    one = _post(client, '{"name":"one"}', "k")
    long = _post(client, '{"name":"long"}', "x" * 128)
    control = _post(client, '{"name":"control"}', "x\u0001y")

    assert one.status_code == long.status_code == control.status_code == 201
    with app.state.database.connection() as connection:
        keys = {
            row["key"]
            for row in connection.execute('SELECT "key" FROM idempotency_records').fetchall()
        }
    assert keys == {"k", "x" * 128, "x\u0001y"}


def test_expired_key_is_treated_as_absent_and_reused(api_context, frozen_clock) -> None:
    app, client = api_context
    app.state.idempotency_store.clock = frozen_clock
    first = _post(client, '{"name":"Before expiry"}', "expiry-key")
    assert first.status_code == 201
    frozen_clock.advance(timedelta(hours=24))

    second = _post(client, '{"name":"After expiry"}', "expiry-key")

    assert second.status_code == 201
    assert "Idempotent-Replay" not in second.headers
    with app.state.database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 2
        assert connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 2
        assert connection.execute("SELECT COUNT(*) FROM idempotency_records").fetchone()[0] == 1


def test_key_is_ignored_on_unkeyed_patch_contract(api_context) -> None:
    app, client = api_context
    created = client.post(
        "/api/v1/projects",
        headers=WRITE_HEADERS,
        json={"name": "Patch scope"},
    ).json()

    response = client.patch(
        f"/api/v1/projects/{created['id']}",
        headers={**WRITE_HEADERS, "Idempotency-Key": "patch-key"},
        json={"description": "patched"},
    )

    assert response.status_code == 200
    with app.state.database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM idempotency_records").fetchone()[0] == 0


def test_concurrent_same_key_requests_create_one_project_and_audit(api_context) -> None:
    app, client = api_context
    barrier = Barrier(2)
    body = '{"name":"Concurrent"}'

    def request() -> tuple[int, bytes, str | None]:
        barrier.wait()
        response = _post(client, body, "concurrent-key")
        return (
            response.status_code,
            response.content,
            response.headers.get("Idempotent-Replay"),
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _index: request(), range(2)))

    assert [result[0] for result in results] == [201, 201]
    assert results[0][1] == results[1][1]
    assert sorted(result[2] or "" for result in results) == ["", "true"]
    with app.state.database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM idempotency_records").fetchone()[0] == 1


def test_idempotency_insert_failure_rolls_back_project_and_audit(
    api_context,
    monkeypatch,
) -> None:
    app, client = api_context

    def fail_remember(*_args, **_kwargs):
        raise RuntimeError("private idempotency insert failure")

    monkeypatch.setattr(app.state.idempotency_store, "remember", fail_remember)
    response = _post(client, '{"name":"Rollback"}', "rollback-key")

    assert response.status_code == 500
    assert "private idempotency insert failure" not in response.text
    with app.state.database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM idempotency_records").fetchone()[0] == 0


class _CommitFailureUnitOfWork:
    def __init__(self, inner, error: sqlite3.Error) -> None:
        self.inner = inner
        self.error = error

    def __enter__(self):
        return self.inner.__enter__()

    def __exit__(self, exc_type, exc, traceback):
        if exc_type is not None:
            return self.inner.__exit__(exc_type, exc, traceback)
        self.inner.__exit__(RuntimeError, RuntimeError("forced rollback"), None)
        raise self.error


class _CommitFailureDatabase:
    def __init__(self, database, error: sqlite3.Error) -> None:
        self.database = database
        self.error = error

    def unit_of_work(self, *, write: bool = True):
        return _CommitFailureUnitOfWork(
            self.database.unit_of_work(write=write),
            self.error,
        )


class _BeginFailureUnitOfWork:
    def __init__(self, error: sqlite3.Error) -> None:
        self.error = error

    def __enter__(self):
        raise self.error

    def __exit__(self, _exc_type, _exc, _traceback):
        return False


class _BeginFailureDatabase:
    def __init__(self, error: sqlite3.Error) -> None:
        self.error = error

    def unit_of_work(self, *, write: bool = True):
        del write
        return _BeginFailureUnitOfWork(self.error)


def _sqlite_error(code: int, stage: str) -> sqlite3.OperationalError:
    error = sqlite3.OperationalError(f"private {stage} failure at C:\\private\\meta.sqlite3")
    error.sqlite_errorcode = code
    return error


@pytest.mark.parametrize(
    ("code", "status", "problem_code"),
    [
        (sqlite3.SQLITE_BUSY, 503, "DATABASE_BUSY"),
        (sqlite3.SQLITE_LOCKED, 500, "INTERNAL_ERROR"),
    ],
)
def test_begin_busy_and_locked_errors_map_without_writes(
    api_context,
    monkeypatch,
    code: int,
    status: int,
    problem_code: str,
) -> None:
    app, client = api_context
    database: Database = app.state.database
    error = _sqlite_error(code, "begin")
    monkeypatch.setattr(app.state, "database", _BeginFailureDatabase(error))

    response = _post(client, '{"name":"Begin failure"}', "begin-key")

    assert response.status_code == status
    assert response.json()["code"] == problem_code
    assert "private begin failure" not in response.text
    with database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0


@pytest.mark.parametrize(
    ("code", "status", "problem_code"),
    [
        (sqlite3.SQLITE_BUSY, 503, "DATABASE_BUSY"),
        (sqlite3.SQLITE_LOCKED, 500, "INTERNAL_ERROR"),
    ],
)
def test_operation_busy_and_locked_errors_map_and_roll_back(
    api_context,
    monkeypatch,
    code: int,
    status: int,
    problem_code: str,
) -> None:
    app, client = api_context
    error = _sqlite_error(code, "operation")

    def fail_active_name_check(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(
        app.state.project_service.repository,
        "active_name_exists",
        fail_active_name_check,
    )
    response = _post(client, '{"name":"Operation failure"}', "operation-key")

    assert response.status_code == status
    assert response.json()["code"] == problem_code
    assert "private operation failure" not in response.text
    with app.state.database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM idempotency_records").fetchone()[0] == 0


def test_real_begin_immediate_busy_maps_to_retryable_503(api_context) -> None:
    app, client = api_context
    database: Database = app.state.database

    with database.connection() as blocker:
        blocker.execute("BEGIN IMMEDIATE")
        response = _post(client, '{"name":"Blocked begin"}', "busy-key")

    assert response.status_code == 503
    assert response.json()["code"] == "DATABASE_BUSY"
    assert response.json()["retryable"] is True
    with database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM idempotency_records").fetchone()[0] == 0


@pytest.mark.parametrize(
    ("code", "status", "problem_code"),
    [
        (sqlite3.SQLITE_BUSY, 503, "DATABASE_BUSY"),
        (sqlite3.SQLITE_LOCKED, 500, "INTERNAL_ERROR"),
    ],
)
def test_commit_busy_and_locked_errors_map_and_roll_back(
    api_context,
    monkeypatch,
    code: int,
    status: int,
    problem_code: str,
) -> None:
    app, client = api_context
    error = _sqlite_error(code, "commit")
    database = app.state.database
    monkeypatch.setattr(
        app.state,
        "database",
        _CommitFailureDatabase(database, error),
    )

    response = _post(client, '{"name":"Commit failure"}', "commit-key")

    assert response.status_code == status
    assert response.json()["code"] == problem_code
    assert "private commit error" not in response.text
    assert "meta.sqlite3" not in response.text
    with database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM idempotency_records").fetchone()[0] == 0
