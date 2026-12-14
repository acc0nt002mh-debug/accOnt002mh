from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from app.storage.migrate import Migrator
from app.storage.sqlite import Database

_PROJECT = "00000000000000000000000001"
_SOURCE_A = "00000000000000000000000002"
_SOURCE_B = "00000000000000000000000003"
_JOB = "00000000000000000000000004"
_DATASET = "00000000000000000000000005"
_RAW = "00000000000000000000000006"
_TYPED = "00000000000000000000000007"
_VERSION = "00000000000000000000000008"
_PROFILE = "00000000000000000000000009"
_CONTEXT = "00000000000000000000000010"
_DIGEST = "a" * 64
_NOW = "2026-12-11T00:00:00.000000Z"


def _legacy_database(tmp_path: Path) -> tuple[Database, Path]:
    migrations = Path(__file__).parents[3] / "app" / "storage" / "migrations"
    migration_dir = tmp_path / "legacy-migrations"
    migration_dir.mkdir()
    for version in range(1, 5):
        path = next(migrations.glob(f"{version:04d}_*.sql"))
        shutil.copy2(path, migration_dir / path.name)
    database = Database(tmp_path / "legacy.sqlite3")
    Migrator(database, migration_dir).apply_all()
    return database, migrations


def _insert_project_sources_and_job(
    connection: sqlite3.Connection, *, second_source: bool = True
) -> None:
    connection.execute(
        """INSERT INTO projects(
               id, name, description, name_key, status, created_at, updated_at
           ) VALUES (?, 'Migration fixture', NULL, 'migration-fixture', 'active', ?, ?)""",
        (_PROJECT, _NOW, _NOW),
    )
    for source_id in (_SOURCE_A, _SOURCE_B) if second_source else (_SOURCE_A,):
        connection.execute(
            """INSERT INTO source_files(
                   id, project_id, original_name, stored_rel_path, size_bytes, sha256,
                   detected_format, imported_via, status, integrity_status, created_at
               ) VALUES (?, ?, 'synthetic.csv', ?, 10, ?, 'csv', 'upload', 'stored',
                         'ok', ?)""",
            (
                source_id,
                _PROJECT,
                f"projects/{_PROJECT}/originals/{source_id}/source.csv",
                _DIGEST,
                _NOW,
            ),
        )
    connection.execute(
        """INSERT INTO jobs(
               id, project_id, source_id, kind, state, request_hash, payload_json,
               progress_json, attempt, fencing_token, created_at, updated_at,
               started_at, finished_at
           ) VALUES (?, ?, ?, 'source_conversion', 'succeeded', ?, '{}',
                     '{"stage":"publishing","completed":0,"total":0,"unit":"items"}',
                     1, 1, ?, ?, ?, ?)""",
        (_JOB, _PROJECT, _SOURCE_B, _DIGEST, _NOW, _NOW, _NOW, _NOW),
    )


def _insert_valid_historical_publication(connection: sqlite3.Connection) -> None:
    _insert_project_sources_and_job(connection)
    # A Dataset may retain Source A as its original identity while a Version is
    # derived from Source B; P0-B must preserve this future-compatible lineage.
    connection.execute(
        "INSERT INTO datasets(id, project_id, source_id, created_at) VALUES (?, ?, ?, ?)",
        (_DATASET, _PROJECT, _SOURCE_A, _NOW),
    )
    for artifact_id, kind, path in (
        (_RAW, "raw_text_parquet", "raw"),
        (_TYPED, "typed_parquet", "typed"),
    ):
        connection.execute(
            """INSERT INTO artifacts(
                   id, project_id, source_id, job_id, kind, stored_rel_path,
                   size_bytes, sha256, state, owns_file, created_at
               ) VALUES (?, ?, ?, ?, ?, ?, 10, ?, 'published', 1, ?)""",
            (
                artifact_id,
                _PROJECT,
                _SOURCE_B,
                _JOB,
                kind,
                f"projects/{_PROJECT}/artifacts/{path}/{artifact_id}/data.parquet",
                _DIGEST,
                _NOW,
            ),
        )
    connection.execute(
        """INSERT INTO dataset_versions(
               id, project_id, dataset_id, source_id, job_id, version_number,
               raw_text_artifact_id, parquet_artifact_id, source_sha256, row_count,
               column_count, schema_json, conversion_manifest_json, created_at
           ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, 1, 1, '[]', '{}', ?)""",
        (_VERSION, _PROJECT, _DATASET, _SOURCE_B, _JOB, _RAW, _TYPED, _DIGEST, _NOW),
    )
    connection.execute(
        """INSERT INTO dataset_profiles(
               id, project_id, dataset_version_id, schema_version, profile_json, created_at
           ) VALUES (?, ?, ?, 1, '{}', ?)""",
        (_PROFILE, _PROJECT, _VERSION, _NOW),
    )
    connection.execute(
        """INSERT INTO dataset_intelligence_contexts(
               id, project_id, dataset_version_id, schema_version, policy_version,
               context_json, created_at
           ) VALUES (?, ?, ?, 1, 1, '{}', ?)""",
        (_CONTEXT, _PROJECT, _VERSION, _NOW),
    )


def test_forward_migration_preserves_valid_history_and_allows_dataset_source_revision(
    tmp_path: Path,
) -> None:
    database, migrations = _legacy_database(tmp_path)
    with database.unit_of_work() as connection:
        _insert_valid_historical_publication(connection)

    Migrator(database, migrations).apply_all()

    with database.connection() as connection:
        assert tuple(
            connection.execute(
                "SELECT id, source_id FROM dataset_versions WHERE id = ?", (_VERSION,)
            ).fetchone()
        ) == (_VERSION, _SOURCE_B)
        dataset = connection.execute(
            "SELECT id, name, description FROM datasets WHERE id = ?", (_DATASET,)
        ).fetchone()
        assert dataset["id"] == _DATASET
        assert dataset["name"] == "Dataset 1"
        assert dataset["description"] is None
        job_payload = connection.execute(
            "SELECT json_extract(payload_json, '$.dataset_id') FROM jobs WHERE id = ?", (_JOB,)
        ).fetchone()[0]
        assert job_payload == _DATASET
        artifacts = connection.execute(
            "SELECT id, state, attempt_fencing_token FROM artifacts ORDER BY id"
        ).fetchall()
        assert [(row["id"], row["state"], row["attempt_fencing_token"]) for row in artifacts] == [
            (_RAW, "published", None),
            (_TYPED, "published", None),
        ]
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("invalid_kind", ["pending", "artifact_source_job", "version_source_job"])
def test_forward_migration_refuses_historical_rows_without_safe_lineage(
    tmp_path: Path, invalid_kind: str
) -> None:
    database, migrations = _legacy_database(tmp_path)
    with database.unit_of_work() as connection:
        _insert_project_sources_and_job(connection)
        connection.execute(
            """UPDATE jobs SET state = 'running', lease_owner = 'legacy-worker',
                      lease_expires_at = '2099-12-11T00:00:00.000000Z', finished_at = NULL
               WHERE id = ?""",
            (_JOB,),
        )
        if invalid_kind == "pending":
            connection.execute(
                """INSERT INTO artifacts(
                       id, project_id, source_id, job_id, kind, stored_rel_path,
                       size_bytes, sha256, state, owns_file, created_at
                   ) VALUES (?, ?, ?, ?, 'typed_parquet', ?, 10, ?, 'publishing', 1, ?)""",
                (
                    _TYPED,
                    _PROJECT,
                    _SOURCE_B,
                    _JOB,
                    f"projects/{_PROJECT}/artifacts/typed/{_TYPED}/data.parquet",
                    _DIGEST,
                    _NOW,
                ),
            )
        elif invalid_kind == "artifact_source_job":
            connection.execute(
                """INSERT INTO artifacts(
                       id, project_id, source_id, job_id, kind, stored_rel_path,
                       size_bytes, sha256, state, owns_file, created_at
                   ) VALUES (?, ?, ?, ?, 'typed_parquet', ?, 10, ?, 'published', 1, ?)""",
                (
                    _TYPED,
                    _PROJECT,
                    _SOURCE_A,
                    _JOB,
                    f"projects/{_PROJECT}/artifacts/typed/{_TYPED}/data.parquet",
                    _DIGEST,
                    _NOW,
                ),
            )
        else:
            connection.execute(
                "INSERT INTO datasets(id, project_id, source_id, created_at) VALUES (?, ?, ?, ?)",
                (_DATASET, _PROJECT, _SOURCE_A, _NOW),
            )
            for artifact_id, kind, path in (
                (_RAW, "raw_text_parquet", "raw"),
                (_TYPED, "typed_parquet", "typed"),
            ):
                connection.execute(
                    """INSERT INTO artifacts(
                           id, project_id, source_id, job_id, kind, stored_rel_path,
                           size_bytes, sha256, state, owns_file, created_at
                       ) VALUES (?, ?, ?, ?, ?, ?, 10, ?, 'published', 1, ?)""",
                    (
                        artifact_id,
                        _PROJECT,
                        _SOURCE_B,
                        _JOB,
                        kind,
                        f"projects/{_PROJECT}/artifacts/{path}/{artifact_id}/data.parquet",
                        _DIGEST,
                        _NOW,
                    ),
                )
            connection.execute(
                """INSERT INTO dataset_versions(
                       id, project_id, dataset_id, source_id, job_id, version_number,
                       raw_text_artifact_id, parquet_artifact_id, source_sha256, row_count,
                       column_count, schema_json, conversion_manifest_json, created_at
                   ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, 1, 1, '[]', '{}', ?)""",
                (_VERSION, _PROJECT, _DATASET, _SOURCE_A, _JOB, _RAW, _TYPED, _DIGEST, _NOW),
            )
            connection.execute(
                """INSERT INTO dataset_profiles(
                       id, project_id, dataset_version_id, schema_version, profile_json, created_at
                   ) VALUES (?, ?, ?, 1, '{}', ?)""",
                (_PROFILE, _PROJECT, _VERSION, _NOW),
            )
            connection.execute(
                """INSERT INTO dataset_intelligence_contexts(
                       id, project_id, dataset_version_id, schema_version, policy_version,
                       context_json, created_at
                   ) VALUES (?, ?, ?, 1, 1, '{}', ?)""",
                (_CONTEXT, _PROJECT, _VERSION, _NOW),
            )

    with pytest.raises(sqlite3.IntegrityError, match="P0-B migration refused"):
        Migrator(database, migrations).apply_all()

    with database.connection() as connection:
        assert (
            connection.execute(
                "SELECT version FROM schema_version ORDER BY version DESC LIMIT 1"
            ).fetchone()["version"]
            == 4
        )
        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(artifacts)").fetchall()
        }
        assert "attempt_fencing_token" not in columns
        expected_artifacts = 2 if invalid_kind == "version_source_job" else 1
        assert (
            connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == expected_artifacts
        )
