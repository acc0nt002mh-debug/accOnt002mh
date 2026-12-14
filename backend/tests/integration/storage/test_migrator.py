from __future__ import annotations

import hashlib
import shutil
import sqlite3
from pathlib import Path

import pytest

from app.storage.migrate import MigrationChecksumMismatch, Migrator
from app.storage.sqlite import Database

_PROJECT_ID = "00000000000000000000000001"


def test_init_migration_applies_once_records_checksum_and_creates_phase_1a_tables(
    tmp_path: Path,
) -> None:
    database = Database(tmp_path / "first.sqlite3")
    source_dir = Path(__file__).parents[3] / "app" / "storage" / "migrations"
    migration_dir = tmp_path / "initial_migration"
    migration_dir.mkdir()
    migration_file = source_dir / "0001_init.sql"
    shutil.copy2(migration_file, migration_dir / migration_file.name)
    expected_checksum = hashlib.sha256(migration_file.read_bytes()).hexdigest()

    first = Migrator(database, migration_dir).apply_all()
    second = Migrator(database, migration_dir).apply_all()

    assert len(first) == 1
    assert first[0].version == 1
    assert first[0].name == "init"
    assert first[0].checksum == expected_checksum
    assert second == ()
    with database.connection() as connection:
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert tables == {
            "schema_version",
            "projects",
            "source_files",
            "audit_events",
            "idempotency_records",
            "sqlite_sequence",
        }
        assert tuple(
            connection.execute("SELECT version, name, checksum FROM schema_version").fetchone()
        ) == (1, "init", expected_checksum)


def test_migration_records_are_strict_and_fk_delete_policy_is_restrict(database: Database) -> None:
    with database.connection() as connection:
        strict_tables = {
            row["name"]: row["strict"] for row in connection.execute("PRAGMA table_list").fetchall()
        }
        assert all(
            strict_tables[name] == 1
            for name in (
                "schema_version",
                "projects",
                "source_files",
                "audit_events",
                "idempotency_records",
                "jobs",
                "job_events",
                "datasets",
                "artifacts",
                "dataset_versions",
                "dataset_profiles",
                "dataset_intelligence_contexts",
            )
        )

    with database.unit_of_work() as connection:
        connection.execute(
            """
            INSERT INTO projects(
                id, name, description, name_key, status, created_at, updated_at
            ) VALUES (?, 'Referenced', NULL, 'referenced', 'active', '2026-12-03Z', '2026-12-03Z')
            """,
            (_PROJECT_ID,),
        )
        connection.execute(
            """
            INSERT INTO source_files(
                id, project_id, original_name, detected_format, imported_via,
                status, created_at
            ) VALUES (?, ?, 'file.csv', 'csv', 'upload', 'receiving', '2026-12-03Z')
            """,
            ("00000000000000000000000002", _PROJECT_ID),
        )

    with database.unit_of_work() as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("DELETE FROM projects WHERE id = ?", (_PROJECT_ID,))


def test_migration_checksum_mismatch_is_refused(tmp_path: Path) -> None:
    source_dir = Path(__file__).parents[3] / "app" / "storage" / "migrations"
    copied_dir = tmp_path / "migrations"
    copied_dir.mkdir()
    shutil.copy2(source_dir / "0001_init.sql", copied_dir / "0001_init.sql")
    database = Database(tmp_path / "checksum.sqlite3")

    Migrator(database, copied_dir).apply_all()
    with (copied_dir / "0001_init.sql").open("ab") as migration_file:
        migration_file.write(b"\n")

    with pytest.raises(MigrationChecksumMismatch):
        Migrator(database, copied_dir).apply_all()


def test_failed_migration_rolls_back_all_schema_and_data_effects(tmp_path: Path) -> None:
    migration_dir = tmp_path / "broken_migrations"
    migration_dir.mkdir()
    (migration_dir / "0001_init.sql").write_text(
        """
        CREATE TABLE schema_version (
            version INTEGER PRIMARY KEY, name TEXT NOT NULL,
            checksum TEXT NOT NULL, applied_at TEXT NOT NULL
        ) STRICT;
        CREATE TABLE should_rollback (id INTEGER PRIMARY KEY) STRICT;
        CREATE TRIGGER should_rollback_trigger BEFORE INSERT ON should_rollback
        BEGIN SELECT RAISE(ABORT, 'trigger body'); END;
        THIS IS NOT SQL;
        """,
        encoding="utf-8",
    )
    database = Database(tmp_path / "broken.sqlite3")

    with pytest.raises(sqlite3.OperationalError):
        Migrator(database, migration_dir).apply_all()

    with database.connection() as connection:
        tables = connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    assert tables == []


def test_strict_tables_reject_values_that_cannot_be_losslessly_coerced(database: Database) -> None:
    with database.unit_of_work() as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO projects(
                    id, name, description, name_key, status, created_at, updated_at
                ) VALUES (?, ?, NULL, 'name', 'active', '2026-12-03Z', '2026-12-03Z')
                """,
                ("00000000000000000000000003", sqlite3.Binary(b"not text")),
            )


def test_v8_database_upgrades_through_additive_deletion_guards(tmp_path: Path) -> None:
    migrations = Path(__file__).parents[3] / "app" / "storage" / "migrations"
    v8_dir = tmp_path / "migrations-v8"
    v8_dir.mkdir()
    for version in range(1, 9):
        migration = next(migrations.glob(f"{version:04d}_*.sql"))
        shutil.copy2(migration, v8_dir / migration.name)

    database = Database(tmp_path / "upgrade-from-v8.sqlite3")
    initial = Migrator(database, v8_dir).apply_all()
    assert [record.version for record in initial] == list(range(1, 9))

    upgraded = Migrator(database, migrations).apply_all()
    assert [record.version for record in upgraded] == [9, 10, 11]
    with database.connection() as connection:
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert connection.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == 11
        trigger_names = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger'"
            ).fetchall()
        }
        assert {
            "dataset_versions_delete_requires_active_scope",
            "dataset_profiles_delete_requires_active_scope",
            "dataset_contexts_delete_requires_active_scope",
            "published_artifacts_delete_requires_active_scope",
            "jobs_delete_requires_active_scope",
            "job_events_delete_requires_active_scope",
            "deletion_operations_exit_requires_consumed_authorizations",
            "deletion_operations_exit_requires_deleted_version",
            "deletion_operations_exit_requires_retired_scope",
        } <= trigger_names
    assert Migrator(database, migrations).apply_all() == ()
