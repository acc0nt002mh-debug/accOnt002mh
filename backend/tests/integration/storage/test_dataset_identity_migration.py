from __future__ import annotations

import json
import shutil
from pathlib import Path

from app.storage.migrate import Migrator
from app.storage.sqlite import Database

_PROJECT = "P" * 26
_SOURCE_A = "A" * 26
_SOURCE_B = "B" * 26
_SOURCE_C = "C" * 26
_DATASET = "D" * 26
_JOB_WITH_VERSION = "J" * 26
_JOB_WITHOUT_VERSION = "K" * 26
_JOB_ORPHANED = "L" * 26
_RAW = "R" * 26
_TYPED = "T" * 26
_VERSION = "V" * 26
_PROFILE = "F" * 26
_CONTEXT = "I" * 26
_SOURCE_HASH = "a" * 64
_RAW_HASH = "b" * 64
_TYPED_HASH = "c" * 64
_NOW = "2026-12-11T00:00:00.000000Z"


def _database_at_v5(tmp_path: Path) -> tuple[Database, Path]:
    migrations = Path(__file__).parents[3] / "app" / "storage" / "migrations"
    migration_dir = tmp_path / "v5-migrations"
    migration_dir.mkdir()
    for version in range(1, 6):
        migration = next(migrations.glob(f"{version:04d}_*.sql"))
        shutil.copy2(migration, migration_dir / migration.name)
    database = Database(tmp_path / "dataset-identity.sqlite3")
    Migrator(database, migration_dir).apply_all()
    return database, migrations


def _seed_legacy_history(database: Database) -> None:
    with database.unit_of_work() as connection:
        connection.execute(
            """INSERT INTO projects(
                   id, name, description, name_key, status, created_at, updated_at
               ) VALUES (?, 'Legacy Project', NULL, 'legacy project', 'active', ?, ?)""",
            (_PROJECT, _NOW, _NOW),
        )
        for source_id in (_SOURCE_A, _SOURCE_B, _SOURCE_C):
            connection.execute(
                """INSERT INTO source_files(
                       id, project_id, original_name, stored_rel_path, size_bytes, sha256,
                       detected_format, imported_via, status, integrity_status, created_at
                   ) VALUES (?, ?, 'same-name.csv', ?, 123, ?, 'csv', 'upload', 'stored',
                             'unverified', ?)""",
                (
                    source_id,
                    _PROJECT,
                    f"projects/{_PROJECT}/originals/{source_id}/source.csv",
                    _SOURCE_HASH,
                    _NOW,
                ),
            )
        connection.execute(
            """INSERT INTO datasets(id, project_id, source_id, created_at)
               VALUES (?, ?, ?, '2026-12-01T00:00:00.000000Z')""",
            (_DATASET, _PROJECT, _SOURCE_A),
        )
        for job_id, source_id, state in (
            (_JOB_WITH_VERSION, _SOURCE_B, "running"),
            (_JOB_WITHOUT_VERSION, _SOURCE_A, "failed"),
            (_JOB_ORPHANED, _SOURCE_C, "failed"),
        ):
            connection.execute(
                """INSERT INTO jobs(
                       id, project_id, source_id, kind, state, request_hash, payload_json,
                       progress_json, attempt, fencing_token, lease_owner, lease_expires_at,
                       created_at, updated_at, started_at, finished_at
                   ) VALUES (?, ?, ?, 'source_conversion', ?, ?, ?,
                             '{"stage":"publishing","completed":0,"total":0,"unit":"items"}',
                             1, 1, ?, ?, ?, ?, ?, ?)""",
                (
                    job_id,
                    _PROJECT,
                    source_id,
                    state,
                    "d" * 64,
                    json.dumps({"source_id": source_id, "options": {}}),
                    "legacy-worker" if state == "running" else None,
                    "2099-12-11T00:00:00.000000Z" if state == "running" else None,
                    _NOW,
                    _NOW,
                    _NOW if state == "running" else None,
                    _NOW if state == "failed" else None,
                ),
            )
        for artifact_id, kind, path, digest in (
            (_RAW, "raw_text_parquet", "raw", _RAW_HASH),
            (_TYPED, "typed_parquet", "typed", _TYPED_HASH),
        ):
            connection.execute(
                """INSERT INTO artifacts(
                       id, project_id, source_id, job_id, kind, stored_rel_path,
                       size_bytes, sha256, state, owns_file, attempt_fencing_token,
                       cleanup_in_progress, created_at
                   ) VALUES (?, ?, ?, ?, ?, ?, 10, ?, 'publishing', 1, 1, 0, ?)""",
                (
                    artifact_id,
                    _PROJECT,
                    _SOURCE_B,
                    _JOB_WITH_VERSION,
                    kind,
                    f"projects/{_PROJECT}/artifacts/{path}/{artifact_id}/data.parquet",
                    digest,
                    _NOW,
                ),
            )
            connection.execute(
                "UPDATE artifacts SET state = 'published' WHERE id = ?", (artifact_id,)
            )
        connection.execute(
            """INSERT INTO dataset_versions(
                   id, project_id, dataset_id, source_id, job_id, version_number,
                   raw_text_artifact_id, parquet_artifact_id, source_sha256, row_count,
                   column_count, schema_json, conversion_manifest_json, created_at
               ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, 2, 1, '[]', '{}', ?)""",
            (
                _VERSION,
                _PROJECT,
                _DATASET,
                _SOURCE_B,
                _JOB_WITH_VERSION,
                _RAW,
                _TYPED,
                _SOURCE_HASH,
                _NOW,
            ),
        )
        connection.execute(
            """INSERT INTO dataset_profiles(
                   id, project_id, dataset_version_id, schema_version, profile_json, created_at
               ) VALUES (?, ?, ?, 1, '{"baseline":true}', ?)""",
            (_PROFILE, _PROJECT, _VERSION, _NOW),
        )
        connection.execute(
            """INSERT INTO dataset_intelligence_contexts(
                   id, project_id, dataset_version_id, schema_version, policy_version,
                   context_json, created_at
               ) VALUES (?, ?, ?, 1, 1, '{"dataset_id":"legacy"}', ?)""",
            (_CONTEXT, _PROJECT, _VERSION, _NOW),
        )


def test_migration_preserves_version_lineage_and_backfills_deterministic_dataset_names(
    tmp_path: Path,
) -> None:
    database, migrations = _database_at_v5(tmp_path)
    _seed_legacy_history(database)

    applied = Migrator(database, migrations).apply_all()
    assert [record.version for record in applied] == [6, 7, 8, 9, 10, 11]

    with database.connection() as connection:
        datasets = connection.execute(
            """SELECT id, project_id, name, name_key, description, created_at
               FROM datasets WHERE project_id = ? ORDER BY name""",
            (_PROJECT,),
        ).fetchall()
        assert [(row["id"], row["name"], row["description"]) for row in datasets] == [
            (_DATASET, "Dataset 1", None),
            (_SOURCE_C, "Dataset 2", None),
        ]
        assert [row["name_key"] for row in datasets] == ["dataset 1", "dataset 2"]

        version = connection.execute(
            """SELECT id, project_id, dataset_id, source_id, job_id, version_number,
                      source_sha256, row_count, raw_text_artifact_id, parquet_artifact_id
               FROM dataset_versions WHERE id = ?""",
            (_VERSION,),
        ).fetchone()
        assert tuple(version) == (
            _VERSION,
            _PROJECT,
            _DATASET,
            _SOURCE_B,
            _JOB_WITH_VERSION,
            1,
            _SOURCE_HASH,
            2,
            _RAW,
            _TYPED,
        )
        assert (
            connection.execute(
                "SELECT id FROM dataset_profiles WHERE dataset_version_id = ?", (_VERSION,)
            ).fetchone()[0]
            == _PROFILE
        )
        assert (
            connection.execute(
                "SELECT id FROM dataset_intelligence_contexts WHERE dataset_version_id = ?",
                (_VERSION,),
            ).fetchone()[0]
            == _CONTEXT
        )
        assert (
            connection.execute(
                "SELECT json_extract(payload_json, '$.dataset_id') FROM jobs WHERE id = ?",
                (_JOB_WITH_VERSION,),
            ).fetchone()[0]
            == _DATASET
        )
        assert (
            connection.execute(
                "SELECT json_extract(payload_json, '$.dataset_id') FROM jobs WHERE id = ?",
                (_JOB_WITHOUT_VERSION,),
            ).fetchone()[0]
            == _DATASET
        )
        assert (
            connection.execute(
                "SELECT json_extract(payload_json, '$.dataset_id') FROM jobs WHERE id = ?",
                (_JOB_ORPHANED,),
            ).fetchone()[0]
            == _SOURCE_C
        )
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

    assert Migrator(database, migrations).apply_all() == ()
