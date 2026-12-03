from __future__ import annotations

import sqlite3

import pytest

from app.storage.sqlite import Database


def test_each_connection_has_required_pragmas(database: Database) -> None:
    for _ in range(2):
        with database.connection() as connection:
            assert connection.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
            assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
            assert connection.execute("PRAGMA recursive_triggers").fetchone()[0] == 1
            assert connection.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
            assert connection.execute("PRAGMA synchronous").fetchone()[0] == 1


def test_write_unit_of_work_uses_begin_immediate_and_rolls_back(database: Database) -> None:
    project_id = "00000000000000000000000001"

    with pytest.raises(RuntimeError, match="rollback sentinel"):
        with database.unit_of_work() as connection:
            assert connection.in_transaction
            connection.execute(
                """
                INSERT INTO projects(
                    id, name, description, name_key, status, created_at, updated_at
                ) VALUES (?, 'Temporary', NULL, 'temporary', 'active', '2026-12-03Z', '2026-12-03Z')
                """,
                (project_id,),
            )
            raise RuntimeError("rollback sentinel")

    with database.connection() as connection:
        assert (
            connection.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone()
            is None
        )


def test_nested_or_reentered_unit_of_work_is_rejected(database: Database) -> None:
    unit_of_work = database.unit_of_work()
    with unit_of_work:
        with pytest.raises(RuntimeError, match="Nested Unit of Work"):
            with database.unit_of_work():
                pass
    with pytest.raises(RuntimeError, match="more than once"):
        with unit_of_work:
            pass


def test_foreign_keys_are_enforced_on_every_connection(database: Database) -> None:
    with database.unit_of_work() as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO source_files(
                    id, project_id, original_name, detected_format, imported_via,
                    status, created_at
                ) VALUES (?, ?, 'file.csv', 'csv', 'upload', 'receiving', '2026-12-03Z')
                """,
                ("00000000000000000000000002", "00000000000000000000000003"),
            )
