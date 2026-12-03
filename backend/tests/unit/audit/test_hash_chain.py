from __future__ import annotations

import json
import multiprocessing
import sqlite3
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from typing import Any

import pytest

from app.audit.service import AuditService, audit_digest
from app.core.actors import Actor
from app.storage.sqlite import Database

_PROJECT_ID = "00000000000000000000000001"
_OTHER_ID = "00000000000000000000000002"
_EVENT_ID = "00000000000000000000000003"
_ACTOR = Actor(kind="user", ref="user-1")


def _seed_project(database: Database) -> None:
    with database.unit_of_work() as connection:
        connection.execute(
            """
            INSERT INTO projects(
                id, name, description, name_key, status, created_at, updated_at
            ) VALUES (?, 'Audit test', NULL, 'audit test', 'active', '2026-12-03Z', '2026-12-03Z')
            """,
            (_PROJECT_ID,),
        )


def _append(
    database: Database,
    service: AuditService,
    action: str = "project.updated",
) -> Any:
    with database.unit_of_work() as connection:
        return service.append(
            connection,
            _ACTOR,
            action,  # type: ignore[arg-type]
            "project",
            _PROJECT_ID,
            project_id=_PROJECT_ID,
            details={"project_id": _PROJECT_ID},
        )


def _snapshot(connection: sqlite3.Connection) -> tuple[tuple[Any, ...], ...]:
    rows = connection.execute("SELECT * FROM audit_events ORDER BY seq").fetchall()
    return tuple(tuple(row) for row in rows)


def _candidate_values(
    *,
    seq: int,
    event_id: str,
    prev_hash: str,
) -> tuple[Any, ...]:
    timestamp = "2026-12-03T00:00:00.000000Z"
    details = {"project_id": _PROJECT_ID}
    digest = audit_digest(
        {
            "seq": seq,
            "id": event_id,
            "ts": timestamp,
            "actor_kind": "system",
            "actor_ref": None,
            "action": "project.updated",
            "object_type": "project",
            "object_id": _PROJECT_ID,
            "project_id": _PROJECT_ID,
            "details": details,
        },
        prev_hash,
    )
    return (
        seq,
        event_id,
        timestamp,
        "system",
        None,
        "project.updated",
        "project",
        _PROJECT_ID,
        _PROJECT_ID,
        json.dumps(details),
        prev_hash,
        digest,
        1,
    )


def _append_in_process(database_path: str, project_id: str, event_count: int) -> int:
    database = Database(database_path)
    service = AuditService()
    for _ in range(event_count):
        with database.unit_of_work() as connection:
            service.append(
                connection,
                Actor(kind="system"),
                "project.updated",
                "project",
                project_id,
                project_id=project_id,
                details={"project_id": project_id},
            )
    return event_count


def test_audit_digest_golden_vector_freezes_event_and_formula() -> None:
    event = {
        "seq": 1,
        "id": _EVENT_ID,
        "ts": "2026-12-03T00:00:00.000000Z",
        "actor_kind": "user",
        "actor_ref": None,
        "action": "project.created",
        "object_type": "project",
        "object_id": _PROJECT_ID,
        "project_id": _PROJECT_ID,
        "details": {"project_id": _PROJECT_ID},
    }

    assert audit_digest(event, "0" * 64) == (
        "f2b3be99d695510c7e0dd35111886b09b075aef11755f2927a7fa2c8491550b5"
    )


def test_append_writes_global_genesis_and_continuous_chain(
    database: Database,
    frozen_clock: Any,
) -> None:
    _seed_project(database)
    service = AuditService(clock=frozen_clock)

    first = _append(database, service, "project.created")
    second = _append(database, service)

    assert first.seq == 1
    assert first.prev_hash == "0" * 64
    assert first.hash_version == 1
    assert second.seq == 2
    assert second.prev_hash == first.hash
    with database.connection() as connection:
        assert service.verify_chain(connection).ok


def test_audit_schema_requires_object_id_and_lowercase_hashes(
    database: Database,
) -> None:
    _seed_project(database)
    first = _append(database, AuditService(), "project.created")
    valid_values = _candidate_values(
        seq=2,
        event_id="00000000000000000000000004",
        prev_hash=first.hash,
    )
    columns = (
        "seq, id, ts, actor_kind, actor_ref, action, object_type, object_id, "
        "project_id, details, prev_hash, hash, hash_version"
    )

    with database.connection() as connection:
        schema = {
            str(row["name"]): row
            for row in connection.execute("PRAGMA table_info(audit_events)").fetchall()
        }
        assert schema["object_id"]["notnull"] == 1
        assert schema["prev_hash"]["notnull"] == 1
        assert schema["hash"]["notnull"] == 1
        before = _snapshot(connection)

    missing_object = list(valid_values)
    missing_object[7] = None
    malformed_hash = list(valid_values)
    malformed_hash[11] = "A" * 64
    for candidate in (missing_object, malformed_hash):
        with pytest.raises(sqlite3.IntegrityError):
            with database.unit_of_work() as connection:
                connection.execute(
                    f"INSERT INTO audit_events ({columns}) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    candidate,
                )
        with database.connection() as connection:
            assert _snapshot(connection) == before


def test_append_requires_the_callers_open_write_transaction(
    database: Database,
) -> None:
    _seed_project(database)
    with database.connection() as connection:
        with pytest.raises(RuntimeError, match="caller's open transaction"):
            AuditService().append(
                connection,
                _ACTOR,
                "project.created",
                "project",
                _PROJECT_ID,
                project_id=_PROJECT_ID,
                details={"project_id": _PROJECT_ID},
            )


@pytest.mark.parametrize(
    "details",
    [
        {"project_id": _PROJECT_ID, "row_value": "private"},
        {"project_id": "x" * 257},
        {"project_id": "C:\\private\\data.csv"},
    ],
)
def test_audit_details_allowlist_rejects_values_and_paths(
    database: Database,
    details: dict[str, str],
) -> None:
    _seed_project(database)
    with database.unit_of_work() as connection:
        with pytest.raises(ValueError):
            AuditService().append(
                connection,
                _ACTOR,
                "project.created",
                "project",
                _PROJECT_ID,
                project_id=_PROJECT_ID,
                details=details,
            )


@pytest.mark.parametrize(
    ("attack", "expected_bad_seq"),
    [
        ("details", 2),
        ("genesis", 1),
        ("prev_hash", 2),
        ("unsupported_version", 2),
        ("hash", 2),
        ("unknown_action", 2),
        ("swap", 1),
        ("delete_middle", 3),
    ],
)
def test_verify_chain_detects_tampering(
    database: Database,
    attack: str,
    expected_bad_seq: int,
) -> None:
    _seed_project(database)
    service = AuditService()
    for _ in range(3):
        _append(database, service)

    with database.unit_of_work() as connection:
        connection.execute("DROP TRIGGER audit_events_no_update")
        connection.execute("DROP TRIGGER audit_events_no_delete")
        if attack == "details":
            connection.execute(
                "UPDATE audit_events SET details = ? WHERE seq = 2",
                (json.dumps({"project_id": _OTHER_ID}),),
            )
        elif attack == "prev_hash":
            connection.execute(
                "UPDATE audit_events SET prev_hash = ? WHERE seq = 2",
                ("f" * 64,),
            )
        elif attack == "genesis":
            connection.execute(
                "UPDATE audit_events SET prev_hash = ? WHERE seq = 1",
                ("f" * 64,),
            )
        elif attack == "unsupported_version":
            connection.execute(
                "UPDATE audit_events SET hash_version = 2 WHERE seq = 2",
            )
        elif attack == "unknown_action":
            connection.execute(
                "UPDATE audit_events SET action = 'project.unknown' WHERE seq = 2",
            )
        elif attack == "hash":
            connection.execute(
                "UPDATE audit_events SET hash = ? WHERE seq = 2",
                ("f" * 64,),
            )
        elif attack == "swap":
            connection.execute("UPDATE audit_events SET seq = -1 WHERE seq = 1")
            connection.execute("UPDATE audit_events SET seq = 1 WHERE seq = 2")
            connection.execute("UPDATE audit_events SET seq = 2 WHERE seq = -1")
        elif attack == "delete_middle":
            connection.execute("DELETE FROM audit_events WHERE seq = 2")

    with database.connection() as connection:
        result = service.verify_chain(connection)
    assert not result.ok
    assert result.first_bad_seq == expected_bad_seq


def test_a_fully_recomputed_unkeyed_chain_can_verify(database: Database) -> None:
    _seed_project(database)
    service = AuditService()
    _append(database, service)
    _append(database, service)

    with database.unit_of_work() as connection:
        connection.execute("DROP TRIGGER audit_events_no_update")
        connection.execute(
            "UPDATE audit_events SET details = ? WHERE seq = 1",
            (json.dumps({"project_id": _OTHER_ID}),),
        )
        previous_hash = "0" * 64
        rows = connection.execute("SELECT * FROM audit_events ORDER BY seq").fetchall()
        for row in rows:
            event = {
                "seq": row["seq"],
                "id": row["id"],
                "ts": row["ts"],
                "actor_kind": row["actor_kind"],
                "actor_ref": row["actor_ref"],
                "action": row["action"],
                "object_type": row["object_type"],
                "object_id": row["object_id"],
                "project_id": row["project_id"],
                "details": json.loads(row["details"]),
            }
            digest = audit_digest(event, previous_hash)
            connection.execute(
                "UPDATE audit_events SET prev_hash = ?, hash = ? WHERE seq = ?",
                (previous_hash, digest, row["seq"]),
            )
            previous_hash = digest

    with database.connection() as connection:
        assert service.verify_chain(connection).ok


@pytest.mark.parametrize(
    "attack",
    [
        "update",
        "delete",
        "replace_seq",
        "replace_id",
        "replace_into",
        "duplicate_id",
        "sequence_conflict",
        "sequence_gap",
        "auto_sequence",
        "wrong_prev_hash",
        "ignore_wrong_prev_hash",
        "ignore_duplicate_id",
        "upsert_id",
        "upsert_seq",
        "upsert_nothing",
    ],
)
def test_database_guard_rejects_adversarial_audit_mutations_without_row_changes(
    database: Database,
    attack: str,
) -> None:
    _seed_project(database)
    first = _append(database, AuditService(), "project.created")
    before: tuple[tuple[Any, ...], ...]
    with database.connection() as connection:
        before = _snapshot(connection)

    new_id = "00000000000000000000000004"
    seq = 2
    event_id = new_id
    prev_hash = first.hash
    sql_prefix = "INSERT INTO audit_events"
    conflict = ""
    columns = (
        "seq, id, ts, actor_kind, actor_ref, action, object_type, object_id, "
        "project_id, details, prev_hash, hash, hash_version"
    )
    if attack == "update":
        sql = "UPDATE audit_events SET action = 'changed' WHERE seq = 1"
        parameters: tuple[Any, ...] = ()
    elif attack == "delete":
        sql = "DELETE FROM audit_events WHERE seq = 1"
        parameters = ()
    else:
        if attack in (
            "replace_seq",
            "replace_into",
            "sequence_conflict",
            "upsert_seq",
        ):
            seq = 1
            if attack in ("replace_seq", "replace_into"):
                prev_hash = "0" * 64
        if attack in (
            "replace_id",
            "duplicate_id",
            "upsert_id",
            "upsert_nothing",
            "ignore_duplicate_id",
        ):
            event_id = first.id
        if attack in ("wrong_prev_hash", "ignore_wrong_prev_hash"):
            prev_hash = "0" * 64
        if attack == "sequence_gap":
            seq = 3
        if attack.startswith("replace"):
            sql_prefix = (
                "INSERT OR REPLACE INTO audit_events"
                if attack == "replace_seq" or attack == "replace_id"
                else "REPLACE INTO audit_events"
            )
        if attack in (
            "ignore_wrong_prev_hash",
            "ignore_duplicate_id",
        ):
            sql_prefix = "INSERT OR IGNORE INTO audit_events"
        if attack == "upsert_id":
            conflict = " ON CONFLICT(id) DO UPDATE SET action = excluded.action"
        elif attack == "upsert_seq":
            conflict = " ON CONFLICT(seq) DO UPDATE SET action = excluded.action"
        elif attack == "upsert_nothing":
            conflict = " ON CONFLICT(id) DO NOTHING"
        if attack == "auto_sequence":
            sql = (
                f"{sql_prefix} (id, ts, actor_kind, actor_ref, action, object_type, "
                "object_id, project_id, details, prev_hash, hash, hash_version) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)" + conflict
            )
            candidate = _candidate_values(
                seq=2,
                event_id=new_id,
                prev_hash=first.hash,
            )
            parameters = (candidate[1], *candidate[2:])
        else:
            sql = (
                f"{sql_prefix} ({columns}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                + conflict
            )
            parameters = _candidate_values(
                seq=seq,
                event_id=event_id,
                prev_hash=prev_hash,
            )

    with pytest.raises(sqlite3.IntegrityError):
        with database.unit_of_work() as connection:
            connection.execute(sql, parameters)

    with database.connection() as connection:
        assert _snapshot(connection) == before


def test_failed_domain_transaction_rolls_back_appended_audit_event(database: Database) -> None:
    _seed_project(database)
    service = AuditService()

    with pytest.raises(RuntimeError, match="domain failure"):
        with database.unit_of_work() as connection:
            service.append(
                connection,
                _ACTOR,
                "project.updated",
                "project",
                _PROJECT_ID,
                project_id=_PROJECT_ID,
                details={"project_id": _PROJECT_ID},
            )
            raise RuntimeError("domain failure")

    with database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 0


def test_threaded_appenders_produce_one_contiguous_verified_chain(database: Database) -> None:
    _seed_project(database)
    service = AuditService()

    def append_many(_: int) -> None:
        for _ in range(5):
            _append(database, service)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(append_many, range(4)))

    with database.connection() as connection:
        sequences = [
            row["seq"]
            for row in connection.execute("SELECT seq FROM audit_events ORDER BY seq").fetchall()
        ]
        assert sequences == list(range(1, 21))
        assert service.verify_chain(connection).ok


def test_process_appenders_produce_one_contiguous_verified_chain(
    database: Database,
) -> None:
    _seed_project(database)
    context = multiprocessing.get_context("spawn")

    with ProcessPoolExecutor(max_workers=2, mp_context=context) as pool:
        results = list(
            pool.map(
                _append_in_process,
                [str(database.path), str(database.path)],
                [_PROJECT_ID, _PROJECT_ID],
                [3, 3],
            )
        )

    assert results == [3, 3]
    service = AuditService()
    with database.connection() as connection:
        sequences = [
            row["seq"]
            for row in connection.execute("SELECT seq FROM audit_events ORDER BY seq").fetchall()
        ]
        assert sequences == list(range(1, 7))
        assert service.verify_chain(connection).ok
