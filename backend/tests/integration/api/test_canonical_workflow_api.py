from __future__ import annotations

import json
import sqlite3
from typing import Any

import pytest

from app.core.canonical_json import sha256
from app.jobs.repository import JobRepository

WRITE_HEADERS = {
    "Origin": "http://localhost:5173",
    "X-XADB-Client": "web",
}
_SOURCE_HASH = "a" * 64
_RAW_HASH = "b" * 64
_PARQUET_HASH = "c" * 64
_SCHEMA = [
    {
        "position": 0,
        "column_id": "column_000001",
        "name": "value",
        "logical_type": "VARCHAR",
        "null_count": 0,
        "empty_string_count": 0,
        "type_conflict_count": 0,
        "inference": "full_data_census",
    }
]
_FINGERPRINT = sha256(_SCHEMA)


def _profile(row_count: int = 2) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "row_count": {"value": row_count, "accuracy": "exact"},
        "column_count": 1,
        "columns": [
            {
                "column_id": "column_000001",
                "name": "value",
                "position": 0,
                "logical_type": "VARCHAR",
            }
        ],
    }


def _create_project(client: Any, name: str) -> str:
    response = client.post(
        "/api/v1/projects",
        headers=WRITE_HEADERS,
        json={"name": name},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _create_dataset(client: Any, project_id: str, name: str) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/projects/{project_id}/datasets",
        headers=WRITE_HEADERS,
        json={"name": name},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _insert_source(
    app: Any,
    project_id: str,
    source_id: str,
    *,
    duplicate_of: str | None = None,
) -> None:
    with app.state.database.unit_of_work() as connection:
        connection.execute(
            """INSERT INTO source_files(
                   id, project_id, original_name, stored_rel_path, size_bytes, sha256,
                   detected_format, imported_via, status, integrity_status, verified_at,
                   duplicate_of, created_at
               ) VALUES (?, ?, 'synthetic.csv', ?, 123, ?, 'csv', 'upload', 'stored',
                         'unverified', NULL, ?, '2026-12-11T00:00:00Z')""",
            (
                source_id,
                project_id,
                f"projects/{project_id}/originals/{duplicate_of or source_id}/source.csv",
                _SOURCE_HASH,
                duplicate_of,
            ),
        )


def _insert_job(
    app: Any,
    project_id: str,
    source_id: str,
    job_id: str,
    state: str,
    *,
    dataset_id: str = "D" * 26,
) -> None:
    active = state in {"running", "cancel_requested"}
    terminal = state in {"succeeded", "failed", "cancelled"}
    now = "2026-12-11T00:00:00Z"
    dataset_name = f"Workflow Dataset {dataset_id[-6:]}"
    with app.state.database.unit_of_work() as connection:
        connection.execute(
            """INSERT OR IGNORE INTO datasets(
                   id, project_id, name, name_key, description, created_at
               )
               VALUES (?, ?, ?, ?, NULL, ?)""",
            (dataset_id, project_id, dataset_name, dataset_name.casefold(), now),
        )
        connection.execute(
            """INSERT INTO jobs(
                   id, project_id, source_id, kind, state, request_hash,
                   payload_json, progress_json, result_json, attempt, fencing_token,
                   lease_owner, lease_expires_at, created_at, updated_at,
                   started_at, finished_at
               ) VALUES (?, ?, ?, 'source_conversion', ?, ?, ?,
                         '{"stage":"queued","completed":0,"total":0,"unit":"items"}',
                         NULL, 1, 1, ?, ?, ?, ?, ?, ?)""",
            (
                job_id,
                project_id,
                source_id,
                state,
                "d" * 64,
                json.dumps({"dataset_id": dataset_id, "source_id": source_id}),
                "test-worker" if active else None,
                "2026-12-11T00:01:00Z" if active else None,
                now,
                now,
                now if state != "queued" else None,
                now if terminal else None,
            ),
        )


def _insert_valid_version(
    app: Any,
    project_id: str,
    source_id: str,
    *,
    job_id: str = "J" * 26,
    version_id: str = "V" * 26,
    artifact_id: str = "A" * 26,
    raw_id: str = "R" * 26,
    dataset_id: str = "D" * 26,
    version_number: int = 1,
    row_count: int = 2,
    manifest_mismatch: bool = False,
    missing_typed_manifest: bool = False,
    include_profile: bool = True,
    profile_json: str | None = None,
) -> None:
    _insert_job(app, project_id, source_id, job_id, "running", dataset_id=dataset_id)
    typed_path = f"projects/{project_id}/artifacts/typed_parquet/{artifact_id}/data.parquet"
    raw_path = f"projects/{project_id}/artifacts/raw_text_parquet/{raw_id}/data.parquet"
    manifest_typed_hash = "e" * 64 if manifest_mismatch else _PARQUET_HASH
    manifest = {
        "schema_version": 1,
        "conversion_engine": "duckdb",
        "source_format": "csv",
        "source_sha256": _SOURCE_HASH,
        "source_size_bytes": 123,
        "schema_policy": "raw_text_then_full_data_census_v1",
        "row_count": row_count,
        "column_count": 1,
        "schema_fingerprint": _FINGERPRINT,
        "raw_text_artifact": {
            "id": raw_id,
            "relative_path": raw_path,
            "size_bytes": 11,
            "sha256": _RAW_HASH,
        },
        "typed_artifact": {
            "id": artifact_id,
            "relative_path": typed_path,
            "size_bytes": 21,
            "sha256": manifest_typed_hash,
        },
    }
    if missing_typed_manifest:
        manifest.pop("typed_artifact")
    result = {
        "dataset_id": dataset_id,
        "dataset_version_id": version_id,
        "artifact_id": artifact_id,
        "row_count": row_count,
        "schema_fingerprint": _FINGERPRINT,
    }
    with app.state.database.unit_of_work() as connection:
        connection.execute(
            "UPDATE jobs SET result_json = ? WHERE id = ?",
            (json.dumps(result, sort_keys=True, separators=(",", ":")), job_id),
        )
        for artifact_id_value, kind, path, size, digest in (
            (raw_id, "raw_text_parquet", raw_path, 11, _RAW_HASH),
            (artifact_id, "typed_parquet", typed_path, 21, _PARQUET_HASH),
        ):
            connection.execute(
                """INSERT INTO artifacts(
                       id, project_id, source_id, job_id, kind, stored_rel_path,
                       size_bytes, sha256, state, owns_file, attempt_fencing_token, created_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'publishing', 1, 1,
                             '2026-12-11T00:00:00Z')""",
                (
                    artifact_id_value,
                    project_id,
                    source_id,
                    job_id,
                    kind,
                    path,
                    size,
                    digest,
                ),
            )
        connection.execute(
            "UPDATE artifacts SET state = 'published' WHERE id IN (?, ?)",
            (raw_id, artifact_id),
        )
        connection.execute(
            """INSERT INTO dataset_versions(
                   id, project_id, dataset_id, source_id, job_id, version_number,
                   raw_text_artifact_id, parquet_artifact_id, source_sha256, row_count,
                   column_count, schema_json, conversion_manifest_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, '2026-12-11T00:00:00Z')""",
            (
                version_id,
                project_id,
                dataset_id,
                source_id,
                job_id,
                version_number,
                raw_id,
                artifact_id,
                _SOURCE_HASH,
                row_count,
                json.dumps(_SCHEMA, sort_keys=True, separators=(",", ":")),
                json.dumps(manifest, sort_keys=True, separators=(",", ":")),
            ),
        )
        if include_profile:
            connection.execute(
                """INSERT INTO dataset_profiles(
                       id, project_id, dataset_version_id, schema_version, profile_json, created_at
                    ) VALUES (?, ?, ?, 1, ?, '2026-12-11T00:00:00Z')""",
                (
                    ("P" * 24) + version_id[-2:],
                    project_id,
                    version_id,
                    profile_json
                    or json.dumps(_profile(row_count), sort_keys=True, separators=(",", ":")),
                ),
            )
        connection.execute(
            """INSERT INTO dataset_intelligence_contexts(
                   id, project_id, dataset_version_id, schema_version, policy_version,
                   context_json, created_at
               ) VALUES (?, ?, ?, 1, 1, '{}', '2026-12-11T00:00:00Z')""",
            (("C" * 24) + version_id[-2:], project_id, version_id),
        )
        connection.execute(
            """UPDATE jobs SET state = 'succeeded', lease_owner = NULL,
                      lease_expires_at = NULL, finished_at = '2026-12-11T00:00:00Z'
               WHERE id = ?""",
            (job_id,),
        )


def _insert_original_parquet_version(app: Any, project_id: str, source_id: str) -> None:
    job_id = "J" * 26
    version_id = "V" * 26
    artifact_id = "A" * 26
    source_path = f"projects/{project_id}/originals/{source_id}/source.parquet"
    manifest = {
        "schema_version": 1,
        "conversion_engine": "pyarrow_validation",
        "source_format": "parquet",
        "source_sha256": _SOURCE_HASH,
        "source_size_bytes": 123,
        "schema_policy": "existing_parquet_preserved_v1",
        "validation": "full_batch_decode",
        "source_schema": _SCHEMA,
        "row_count": 2,
        "column_count": 1,
        "typed_artifact": {
            "id": artifact_id,
            "relative_path": source_path,
            "size_bytes": 123,
            "sha256": _SOURCE_HASH,
            "references_original_source": True,
        },
    }
    result = {
        "dataset_id": "D" * 26,
        "dataset_version_id": version_id,
        "artifact_id": artifact_id,
        "row_count": 2,
        "schema_fingerprint": _FINGERPRINT,
    }
    with app.state.database.unit_of_work() as connection:
        connection.execute(
            "UPDATE source_files SET detected_format = 'parquet', stored_rel_path = ? WHERE id = ?",
            (source_path, source_id),
        )
        connection.execute(
            """INSERT INTO datasets(id, project_id, name, name_key, description, created_at)
               VALUES (?, ?, 'Workflow Dataset', 'workflow dataset', NULL,
                       '2026-12-11T00:00:00Z')""",
            ("D" * 26, project_id),
        )
        connection.execute(
            """INSERT INTO jobs(
                   id, project_id, source_id, kind, state, request_hash,
                   payload_json, progress_json, result_json, attempt, fencing_token,
                   lease_owner, lease_expires_at, created_at, updated_at, started_at, finished_at
               ) VALUES (?, ?, ?, 'source_conversion', 'running', ?, ?,
                         '{"stage":"publishing","completed":0,"total":0,"unit":"items"}',
                         ?, 1, 1, 'test-worker', '2099-12-11T00:00:00Z',
                         '2026-12-11T00:00:00Z', '2026-12-11T00:00:00Z',
                         '2026-12-11T00:00:00Z', NULL)""",
            (
                job_id,
                project_id,
                source_id,
                "d" * 64,
                json.dumps({"dataset_id": "D" * 26, "source_id": source_id}),
                json.dumps(result, sort_keys=True, separators=(",", ":")),
            ),
        )
        connection.execute(
            """INSERT INTO artifacts(
                   id, project_id, source_id, job_id, kind, stored_rel_path,
                   size_bytes, sha256, state, owns_file, attempt_fencing_token, created_at
               ) VALUES (?, ?, ?, ?, 'typed_parquet', ?, 123, ?, 'publishing', 0, 1,
                         '2026-12-11T00:00:00Z')""",
            (artifact_id, project_id, source_id, job_id, source_path, _SOURCE_HASH),
        )
        connection.execute("UPDATE artifacts SET state = 'published' WHERE id = ?", (artifact_id,))
        connection.execute(
            """INSERT INTO dataset_versions(
                   id, project_id, dataset_id, source_id, job_id, version_number,
                   raw_text_artifact_id, parquet_artifact_id, source_sha256, row_count,
                   column_count, schema_json, conversion_manifest_json, created_at
               ) VALUES (?, ?, ?, ?, ?, 1, NULL, ?, ?, 2, 1, ?, ?,
                         '2026-12-11T00:00:00Z')""",
            (
                version_id,
                project_id,
                "D" * 26,
                source_id,
                job_id,
                artifact_id,
                _SOURCE_HASH,
                json.dumps(_SCHEMA, sort_keys=True, separators=(",", ":")),
                json.dumps(manifest, sort_keys=True, separators=(",", ":")),
            ),
        )
        connection.execute(
            """INSERT INTO dataset_profiles(
                   id, project_id, dataset_version_id, schema_version, profile_json, created_at
                ) VALUES (?, ?, ?, 1, ?, '2026-12-11T00:00:00Z')""",
            (
                "P" * 26,
                project_id,
                version_id,
                json.dumps(_profile(2), sort_keys=True, separators=(",", ":")),
            ),
        )
        connection.execute(
            """INSERT INTO dataset_intelligence_contexts(
                   id, project_id, dataset_version_id, schema_version, policy_version,
                   context_json, created_at
               ) VALUES (?, ?, ?, 1, 1, '{}', '2026-12-11T00:00:00Z')""",
            ("C" * 26, project_id, version_id),
        )
        connection.execute(
            """UPDATE jobs SET state = 'succeeded', lease_owner = NULL,
                      lease_expires_at = NULL, finished_at = '2026-12-11T00:00:00Z'
               WHERE id = ?""",
            (job_id,),
        )


def _stages(client: Any, project_id: str) -> dict[str, dict[str, Any]]:
    response = client.get(f"/api/v1/projects/{project_id}/workflow")
    assert response.status_code == 200, response.text
    return {item["stage"]: item for item in response.json()["stages"]}


def test_empty_project_canonical_and_profile_are_not_started(api_context: Any) -> None:
    app, client = api_context
    project_id = _create_project(client, "Empty workflow")

    stages = _stages(client, project_id)

    assert stages["canonical"]["status"] == "not_started"
    assert stages["canonical"]["detail_counts"]["stored_sources"] == 0
    assert stages["canonical"]["source_details"] == []
    assert stages["profile"]["status"] == "not_started"
    assert app.state.project_service.workflow(project_id).next_stage == "intake"


def test_stored_source_without_conversion_is_not_started(api_context: Any) -> None:
    app, client = api_context
    project_id = _create_project(client, "Stored only")
    _insert_source(app, project_id, "S" * 26)

    stage = _stages(client, project_id)["canonical"]

    assert stage["status"] == "not_started"
    assert stage["detail_counts"]["sources_without_valid_versions"] == 1
    detail = stage["source_details"][0]
    assert detail["filename"] == "synthetic.csv"
    assert detail["intake_status"] == "stored"
    assert detail["integrity_status"] == "unverified"
    assert detail["canonical_status"] == "not_started"
    assert "canonical_not_started" in detail["reason_codes"]
    assert detail["next_action"]["label"] == "Create Dataset Version"
    assert "sha256" not in detail and "stored_rel_path" not in detail


def test_valid_publication_counts_duplicate_sources_independently_and_profile_stays_open(
    api_context: Any,
) -> None:
    app, client = api_context
    project_id = _create_project(client, "Published workflow")
    source_id = "S" * 26
    duplicate_id = "T" * 26
    _insert_source(app, project_id, source_id)
    _insert_source(app, project_id, duplicate_id, duplicate_of=source_id)
    _insert_valid_version(app, project_id, source_id)

    stages = _stages(client, project_id)

    assert stages["canonical"]["status"] == "needs_attention"
    assert stages["canonical"]["detail_counts"]["published_versions"] == 1
    assert stages["canonical"]["detail_counts"]["duplicate_sources"] == 1
    assert stages["canonical"]["detail_counts"]["sources_without_valid_versions"] == 1
    assert stages["profile"]["status"] == "not_started"


def test_complete_project_with_valid_version_is_done(api_context: Any) -> None:
    app, client = api_context
    project_id = _create_project(client, "Complete workflow")
    source_id = "S" * 26
    _insert_source(app, project_id, source_id)
    _insert_valid_version(app, project_id, source_id)

    stage = _stages(client, project_id)["canonical"]

    assert stage["status"] == "done"
    assert stage["detail_counts"]["sources_with_valid_versions"] == 1
    assert stage["detail_counts"]["invalid_versions"] == 0
    detail = stage["source_details"][0]
    assert detail["canonical_status"] == "done"
    assert detail["integrity_status"] == "unverified"
    assert detail["latest_valid_version"]["version_number"] == 1
    assert detail["next_action"]["label"] == "Open Dataset Version"
    assert client.get(f"/api/v1/projects/{project_id}/workflow").json()["next_stage"] == "explore"


def test_integrity_mismatch_invalidates_canonical_version_and_needs_attention(
    api_context: Any,
) -> None:
    app, client = api_context
    project_id = _create_project(client, "Integrity mismatch")
    source_id = "S" * 26
    _insert_source(app, project_id, source_id)
    _insert_valid_version(app, project_id, source_id)
    with app.state.database.unit_of_work() as connection:
        connection.execute(
            "UPDATE source_files SET integrity_status = 'mismatch' WHERE id = ?",
            (source_id,),
        )

    canonical = _stages(client, project_id)["canonical"]
    detail = canonical["source_details"][0]

    assert canonical["status"] == "needs_attention"
    assert canonical["detail_counts"]["sources_with_valid_versions"] == 0
    assert canonical["detail_counts"]["invalid_versions"] == 1
    assert canonical["detail_counts"]["integrity_mismatch_sources"] == 1
    assert detail["integrity_status"] == "mismatch"
    assert detail["latest_valid_version"] is None
    assert "integrity_mismatch" in detail["reason_codes"]


def test_existing_parquet_version_uses_original_artifact_after_full_validation(
    api_context: Any,
) -> None:
    app, client = api_context
    project_id = _create_project(client, "Existing Parquet")
    source_id = "S" * 26
    _insert_source(app, project_id, source_id)
    _insert_original_parquet_version(app, project_id, source_id)

    stage = _stages(client, project_id)["canonical"]

    assert stage["status"] == "done"
    assert stage["detail_counts"]["published_versions"] == 1


def test_manifest_artifact_mismatch_fails_closed(api_context: Any) -> None:
    app, client = api_context
    project_id = _create_project(client, "Invalid publication")
    source_id = "S" * 26
    _insert_source(app, project_id, source_id)
    _insert_valid_version(app, project_id, source_id, manifest_mismatch=True)

    stage = _stages(client, project_id)["canonical"]

    assert stage["status"] == "needs_attention"
    assert stage["detail_counts"]["invalid_versions"] == 1
    assert stage["detail_counts"]["sources_with_valid_versions"] == 0
    assert "publication_metadata_invalid" in stage["source_details"][0]["reason_codes"]


def test_missing_artifact_manifest_metadata_fails_closed(api_context: Any) -> None:
    app, client = api_context
    project_id = _create_project(client, "Missing artifact manifest")
    source_id = "S" * 26
    _insert_source(app, project_id, source_id)
    _insert_valid_version(app, project_id, source_id, missing_typed_manifest=True)

    stage = _stages(client, project_id)["canonical"]

    assert stage["status"] == "needs_attention"
    assert stage["detail_counts"]["invalid_versions"] == 1


def test_legacy_empty_version_is_not_accepted_as_canonical_data(api_context: Any) -> None:
    app, client = api_context
    project_id = _create_project(client, "Empty legacy version")
    source_id = "S" * 26
    _insert_source(app, project_id, source_id)
    _insert_valid_version(app, project_id, source_id, row_count=0)

    stage = _stages(client, project_id)["canonical"]

    assert stage["status"] == "needs_attention"
    assert stage["detail_counts"]["invalid_versions"] == 1
    assert stage["detail_counts"]["sources_with_valid_versions"] == 0


def test_active_conversion_is_running(api_context: Any) -> None:
    app, client = api_context
    project_id = _create_project(client, "Active conversion")
    source_id = "S" * 26
    _insert_source(app, project_id, source_id)
    _insert_job(app, project_id, source_id, "J" * 26, "running")

    stage = _stages(client, project_id)["canonical"]

    assert stage["status"] == "running"
    assert stage["detail_counts"]["active_conversions"] == 1
    assert stage["source_details"][0]["canonical_status"] == "running"
    assert stage["source_details"][0]["conversion_job"]["state"] == "running"
    assert stage["source_details"][0]["next_action"]["label"] == "View progress"


def test_failed_or_cancelled_uncovered_conversion_needs_attention(api_context: Any) -> None:
    app, client = api_context
    project_id = _create_project(client, "Failed conversion")
    failed_source = "S" * 26
    cancelled_source = "T" * 26
    _insert_source(app, project_id, failed_source)
    _insert_source(app, project_id, cancelled_source)
    _insert_job(app, project_id, failed_source, "F" * 26, "failed")
    _insert_job(app, project_id, cancelled_source, "C" * 26, "cancelled")
    with app.state.database.unit_of_work() as connection:
        connection.execute(
            "UPDATE jobs SET error_code = 'CONVERSION_FAILED' WHERE id = ?",
            ("F" * 26,),
        )
        connection.execute(
            """INSERT INTO job_events(job_id, event_no, event_type, payload_json, created_at)
               VALUES (?, 1, 'job.failed', ?, '2026-12-11T00:02:00Z')""",
            (
                "F" * 26,
                json.dumps(
                    {"failure_stage": "schema_census", "error_category": "conversion"},
                    sort_keys=True,
                    separators=(",", ":"),
                ),
            ),
        )

    stage = _stages(client, project_id)["canonical"]

    assert stage["status"] == "needs_attention"
    assert stage["detail_counts"]["failed_conversions"] == 1
    assert stage["detail_counts"]["cancelled_conversions"] == 1
    assert stage["detail_counts"]["cancelled_uncovered_sources"] == 1
    details = {item["source_id"]: item for item in stage["source_details"]}
    assert details[failed_source]["conversion_job"]["error_code"] == "CONVERSION_FAILED"
    assert details[failed_source]["conversion_job"]["failure_stage"] == "schema_census"
    assert "conversion_failed" in details[failed_source]["reason_codes"]
    assert details[failed_source]["next_action"]["label"] == "Review conversion"
    assert "conversion_cancelled" in details[cancelled_source]["reason_codes"]


def test_historical_failure_does_not_override_a_later_valid_publication(api_context: Any) -> None:
    app, client = api_context
    project_id = _create_project(client, "Later valid publication")
    source_id = "S" * 26
    _insert_source(app, project_id, source_id)
    _insert_job(app, project_id, source_id, "A" * 26, "failed")
    _insert_valid_version(app, project_id, source_id, job_id="Z" * 26)

    stage = _stages(client, project_id)["canonical"]
    detail = stage["source_details"][0]

    assert stage["status"] == "done"
    assert stage["detail_counts"]["failed_conversions"] == 1
    assert detail["canonical_status"] == "done"
    assert detail["conversion_job"]["state"] == "succeeded"
    assert "conversion_failed" not in detail["reason_codes"]


def test_cancelled_retry_does_not_invalidate_an_existing_valid_version(api_context: Any) -> None:
    app, client = api_context
    project_id = _create_project(client, "Cancelled retry")
    source_id = "S" * 26
    _insert_source(app, project_id, source_id)
    _insert_valid_version(app, project_id, source_id)
    _insert_job(app, project_id, source_id, "Z" * 26, "cancelled")

    stage = _stages(client, project_id)["canonical"]
    detail = stage["source_details"][0]

    assert stage["status"] == "done"
    assert stage["detail_counts"]["sources_with_valid_versions"] == 1
    assert stage["detail_counts"]["cancelled_uncovered_sources"] == 0
    assert detail["canonical_status"] == "done"
    assert detail["latest_valid_version"]["version_number"] == 1
    assert detail["conversion_job"]["state"] == "cancelled"
    assert "conversion_cancelled" in detail["reason_codes"]


def test_database_rejects_succeeded_conversion_without_a_complete_version(api_context: Any) -> None:
    app, client = api_context
    project_id = _create_project(client, "Conversion without publication")
    source_id = "S" * 26
    _insert_source(app, project_id, source_id)
    with pytest.raises(
        sqlite3.IntegrityError, match="cannot succeed without a complete Dataset Version"
    ):
        _insert_job(app, project_id, source_id, "J" * 26, "succeeded")
    with app.state.database.connection() as connection:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM jobs WHERE project_id = ?", (project_id,)
            ).fetchone()[0]
            == 0
        )


def test_intake_workflow_details_separate_intake_and_integrity_states(api_context: Any) -> None:
    app, client = api_context
    project_id = _create_project(client, "Intake status reasons")
    failed_id = "F" * 26
    unverified_id = "U" * 26
    _insert_source(app, project_id, failed_id)
    _insert_source(app, project_id, unverified_id)
    with app.state.database.unit_of_work() as connection:
        connection.execute(
            "UPDATE source_files SET status = 'failed', integrity_status = 'mismatch' WHERE id = ?",
            (failed_id,),
        )

    workflow = _stages(client, project_id)
    intake = workflow["intake"]
    details = {item["source_id"]: item for item in intake["source_details"]}

    assert intake["status"] == "needs_attention"
    assert intake["detail_counts"]["failed"] == 1
    assert intake["detail_counts"]["integrity_mismatch"] == 1
    assert details[failed_id]["intake_status"] == "failed"
    assert details[failed_id]["integrity_status"] == "mismatch"
    assert "intake_failed" in details[failed_id]["reason_codes"]
    assert "integrity_mismatch" in details[failed_id]["reason_codes"]
    assert details[unverified_id]["integrity_status"] == "unverified"
    assert details[unverified_id]["reason_codes"] == []


def test_cancelled_upload_is_reported_separately_from_failed_intake(api_context: Any) -> None:
    app, client = api_context
    project_id = _create_project(client, "Cancelled intake")
    source_id = "S" * 26
    job_id = "U" * 26
    _insert_source(app, project_id, source_id)
    with app.state.database.unit_of_work() as connection:
        connection.execute(
            "UPDATE source_files SET status = 'failed' WHERE id = ?",
            (source_id,),
        )
        connection.execute(
            """INSERT INTO jobs(
                   id, project_id, source_id, kind, state, request_hash, payload_json,
                   progress_json, attempt, fencing_token, created_at, updated_at,
                   started_at, finished_at
               ) VALUES (?, ?, ?, 'source_upload', 'cancelled', ?, '{}',
                         '{"stage":"validating","completed":0,"total":1,"unit":"items"}',
                         1, 1, '2026-12-11T00:00:00Z', '2026-12-11T00:01:00Z',
                         '2026-12-11T00:00:00Z', '2026-12-11T00:01:00Z')""",
            (job_id, project_id, source_id, "f" * 64),
        )

    intake = _stages(client, project_id)["intake"]
    detail = intake["source_details"][0]

    assert intake["detail_counts"]["failed"] == 0
    assert intake["detail_counts"]["cancelled"] == 1
    assert intake["status"] == "needs_attention"
    assert detail["reason_codes"] == ["intake_cancelled"]
    assert detail["upload_job"]["state"] == "cancelled"


def _version_workflow(client: Any, project_id: str, dataset_id: str, version_id: str) -> Any:
    return client.get(
        f"/api/v1/projects/{project_id}/datasets/{dataset_id}/versions/{version_id}/workflow"
    )


def test_version_workflow_valid_profile_and_unavailable_capabilities(api_context: Any) -> None:
    app, client = api_context
    project_id = _create_project(client, "Version workflow")
    dataset = _create_dataset(client, project_id, "Version workflow dataset")
    source_id = "S" * 26
    version_id = "V" * 26
    _insert_source(app, project_id, source_id)
    _insert_valid_version(
        app, project_id, source_id, dataset_id=dataset["id"], version_id=version_id
    )

    response = _version_workflow(client, project_id, dataset["id"], version_id)

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["project_id"], body["dataset_id"], body["version_id"]) == (
        project_id,
        dataset["id"],
        version_id,
    )
    nodes = {node["stage"]: node for node in body["nodes"]}
    assert nodes["canonical"]["state"] == "done"
    assert nodes["baseline_profile"]["state"] == "done"
    assert nodes["baseline_profile"]["reason_code"] == "baseline_profile_valid"
    assert nodes["extended_profile"]["state"] == "unavailable"
    assert nodes["explore"]["state"] == "unavailable"
    assert nodes["explore"]["optional"] is True
    assert nodes["quality"]["state"] == "unavailable"
    assert nodes["cleaning_proposal"]["state"] == "unavailable"
    assert nodes["plan"]["state"] == "unavailable"
    assert body["next_action"] == {
        "kind": "capability_unavailable",
        "dataset_id": dataset["id"],
        "version_id": version_id,
        "source_id": None,
        "job_id": None,
        "stage": "quality",
        "reason_code": "quality_unavailable",
        "action": None,
    }


@pytest.mark.parametrize(
    ("profile_json", "expected_reason"),
    [
        ("{}", "baseline_profile_invalid"),
    ],
)
def test_valid_version_with_missing_or_inconsistent_profile_fails_closed(
    api_context: Any,
    profile_json: str | None,
    expected_reason: str,
) -> None:
    app, client = api_context
    project_id = _create_project(client, f"Profile {expected_reason}")
    dataset = _create_dataset(client, project_id, "Profile dataset")
    source_id = "S" * 26
    version_id = "V" * 26
    _insert_source(app, project_id, source_id)
    _insert_valid_version(
        app,
        project_id,
        source_id,
        dataset_id=dataset["id"],
        version_id=version_id,
        profile_json=profile_json,
    )

    response = _version_workflow(client, project_id, dataset["id"], version_id)

    assert response.status_code == 200, response.text
    nodes = {node["stage"]: node for node in response.json()["nodes"]}
    assert nodes["canonical"]["state"] == "done"
    assert nodes["baseline_profile"]["state"] == "failed"
    assert nodes["baseline_profile"]["reason_code"] == expected_reason
    assert response.json()["next_action"]["kind"] == "attention_required"
    assert response.json()["next_action"]["stage"] == "baseline_profile"


def test_missing_baseline_profile_is_classified_as_failed() -> None:
    from app.datasets.workflow import CanonicalDataWorkflowProvider

    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    version = connection.execute("SELECT 2 AS row_count, 1 AS column_count").fetchone()
    connection.close()
    assert version is not None

    assert CanonicalDataWorkflowProvider._profile_state(version, None) == (
        "failed",
        "baseline_profile_missing",
    )


def test_version_workflow_rejects_mismatched_triple_with_generic_404(api_context: Any) -> None:
    app, client = api_context
    project_id = _create_project(client, "Version scope")
    other_project_id = _create_project(client, "Other Version scope")
    dataset = _create_dataset(client, project_id, "Owned dataset")
    other_dataset = _create_dataset(client, project_id, "Sibling dataset")
    source_id = "S" * 26
    version_id = "V" * 26
    _insert_source(app, project_id, source_id)
    _insert_valid_version(
        app, project_id, source_id, dataset_id=dataset["id"], version_id=version_id
    )

    responses = (
        _version_workflow(client, project_id, other_dataset["id"], version_id),
        _version_workflow(client, other_project_id, dataset["id"], version_id),
        _version_workflow(client, project_id, dataset["id"], "N" * 26),
    )
    assert all(response.status_code == 404 for response in responses)
    assert {response.json()["code"] for response in responses} == {"DATASET_VERSION_NOT_FOUND"}
    assert {response.json()["detail"] for response in responses} == {
        "The requested Dataset Version was not found in this Project."
    }


def test_invalid_publication_is_failed_in_version_and_project_read_models(api_context: Any) -> None:
    app, client = api_context
    project_id = _create_project(client, "Invalid Version workflow")
    dataset = _create_dataset(client, project_id, "Invalid Version dataset")
    source_id = "S" * 26
    version_id = "V" * 26
    _insert_source(app, project_id, source_id)
    _insert_valid_version(
        app,
        project_id,
        source_id,
        dataset_id=dataset["id"],
        version_id=version_id,
        manifest_mismatch=True,
    )

    version_response = _version_workflow(client, project_id, dataset["id"], version_id)
    assert version_response.status_code == 200, version_response.text
    version_nodes = {node["stage"]: node for node in version_response.json()["nodes"]}
    assert version_nodes["canonical"]["state"] == "failed"
    assert version_nodes["canonical"]["reason_code"] == "publication_metadata_invalid"
    project_response = client.get(f"/api/v1/projects/{project_id}/workflow")
    assert project_response.status_code == 200, project_response.text
    action = project_response.json()["next_action"]
    assert action["kind"] == "attention_required"
    assert action["dataset_id"] == dataset["id"]
    assert action["version_id"] == version_id
    assert action["stage"] == "canonical"


def test_version_workflow_get_is_side_effect_free(api_context: Any) -> None:
    app, client = api_context
    project_id = _create_project(client, "Read-only version workflow")
    dataset = _create_dataset(client, project_id, "Read-only dataset")
    source_id = "S" * 26
    version_id = "V" * 26
    _insert_source(app, project_id, source_id)
    _insert_valid_version(
        app, project_id, source_id, dataset_id=dataset["id"], version_id=version_id
    )
    tables = (
        "jobs",
        "job_events",
        "dataset_versions",
        "artifacts",
        "dataset_profiles",
        "dataset_intelligence_contexts",
    )

    def counts() -> tuple[int, ...]:
        with app.state.database.connection() as connection:
            return tuple(
                int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                for table in tables
            )

    before = counts()
    assert _version_workflow(client, project_id, dataset["id"], version_id).status_code == 200
    assert client.get(f"/api/v1/projects/{project_id}/workflow").status_code == 200
    assert counts() == before


def test_project_workflow_builds_dataset_scoped_latest_valid_versions(api_context: Any) -> None:
    app, client = api_context
    project_id = _create_project(client, "Dataset aggregate")
    alpha = _create_dataset(client, project_id, "Alpha")
    beta = _create_dataset(client, project_id, "Beta")
    source_ids = ("S" * 26, "T" * 26, "U" * 26)
    for source_id in source_ids:
        _insert_source(app, project_id, source_id)
    _insert_valid_version(
        app,
        project_id,
        source_ids[0],
        dataset_id=alpha["id"],
        job_id="J" * 24 + "01",
        version_id="V" * 24 + "01",
        artifact_id="A" * 24 + "01",
        raw_id="R" * 24 + "01",
        version_number=1,
        row_count=2,
    )
    _insert_valid_version(
        app,
        project_id,
        source_ids[1],
        dataset_id=alpha["id"],
        job_id="J" * 24 + "02",
        version_id="V" * 24 + "02",
        artifact_id="A" * 24 + "02",
        raw_id="R" * 24 + "02",
        version_number=2,
        row_count=3,
    )
    _insert_valid_version(
        app,
        project_id,
        source_ids[2],
        dataset_id=beta["id"],
        job_id="J" * 24 + "03",
        version_id="V" * 24 + "03",
        artifact_id="A" * 24 + "03",
        raw_id="R" * 24 + "03",
        version_number=1,
        row_count=4,
    )

    response = client.get(f"/api/v1/projects/{project_id}/workflow")
    assert response.status_code == 200, response.text
    summary = {item["dataset_id"]: item for item in response.json()["datasets"]}
    assert summary[alpha["id"]]["version_count"] == 2
    assert summary[alpha["id"]]["latest_valid_version"]["version_number"] == 2
    assert summary[alpha["id"]]["latest_valid_version"]["row_count"] == 3
    assert summary[beta["id"]]["version_count"] == 1
    assert summary[beta["id"]]["latest_valid_version"]["version_number"] == 1
    assert summary[beta["id"]]["latest_valid_version"]["row_count"] == 4
    assert summary[alpha["id"]]["latest_operation"]["job_id"] == "J" * 24 + "02"
    assert summary[beta["id"]]["latest_operation"]["job_id"] == "J" * 24 + "03"
    assert all(
        node["stage"] != "explore" or node["optional"]
        for item in summary.values()
        for node in item["latest_valid_nodes"]
    )
    action = response.json()["next_action"]
    assert action["kind"] == "capability_unavailable"
    assert action["stage"] == "quality"
    assert action["dataset_id"] in {alpha["id"], beta["id"]}
    assert action["version_id"] in {"V" * 24 + "02", "V" * 24 + "03"}


def test_failure_attention_is_dataset_scoped_and_retry_supersedes_failure(
    api_context: Any,
) -> None:
    app, client = api_context
    project_id = _create_project(client, "Sibling failure isolation")
    failed_dataset = _create_dataset(client, project_id, "Failed Dataset")
    healthy_dataset = _create_dataset(client, project_id, "Healthy Dataset")
    failed_source = "S" * 26
    healthy_source = "T" * 26
    _insert_source(app, project_id, failed_source)
    _insert_source(app, project_id, healthy_source)
    _insert_job(
        app,
        project_id,
        failed_source,
        "F" * 26,
        "failed",
        dataset_id=failed_dataset["id"],
    )
    _insert_valid_version(
        app,
        project_id,
        healthy_source,
        dataset_id=healthy_dataset["id"],
        job_id="Z" * 26,
        version_id="B" * 26,
        artifact_id="C" * 26,
        raw_id="R" * 24 + "02",
    )

    workflow = client.get(f"/api/v1/projects/{project_id}/workflow").json()
    summaries = {item["dataset_id"]: item for item in workflow["datasets"]}
    assert workflow["next_action"]["kind"] == "attention_required"
    assert workflow["next_action"]["dataset_id"] == failed_dataset["id"]
    assert workflow["next_action"]["job_id"] == "F" * 26
    assert summaries[failed_dataset["id"]]["attention_state"] == "needs_attention"
    assert summaries[healthy_dataset["id"]]["attention_state"] == "none"
    assert summaries[healthy_dataset["id"]]["latest_operation"]["job_id"] == "Z" * 26
    assert summaries[healthy_dataset["id"]]["latest_valid_nodes"][1]["state"] == "done"

    retry_project = _create_project(client, "Retry resolves failure")
    retry_dataset = _create_dataset(client, retry_project, "Retry Dataset")
    retry_source = "U" * 26
    _insert_source(app, retry_project, retry_source)
    _insert_job(
        app,
        retry_project,
        retry_source,
        "F" * 24 + "01",
        "failed",
        dataset_id=retry_dataset["id"],
    )
    _insert_valid_version(
        app,
        retry_project,
        retry_source,
        dataset_id=retry_dataset["id"],
        job_id="Z" * 24 + "02",
        version_id="W" * 26,
        artifact_id="X" * 26,
        raw_id="Y" * 26,
    )
    retry_workflow = client.get(f"/api/v1/projects/{retry_project}/workflow").json()
    assert retry_workflow["next_action"]["kind"] == "capability_unavailable"
    assert retry_workflow["next_action"]["stage"] == "quality"


def test_project_next_action_for_empty_stored_and_missing_dataset_cases(api_context: Any) -> None:
    app, client = api_context
    empty_project = _create_project(client, "No sources")
    empty_action = client.get(f"/api/v1/projects/{empty_project}/workflow").json()["next_action"]
    assert empty_action["kind"] == "add_source"
    assert empty_action["action"]["route"] == f"/p/{empty_project}/sources"

    source_project = _create_project(client, "Needs Dataset")
    _insert_source(app, source_project, "S" * 26)
    source_action = client.get(f"/api/v1/projects/{source_project}/workflow").json()["next_action"]
    assert source_action["kind"] == "create_dataset"

    conversion_project = _create_project(client, "Needs conversion target")
    dataset = _create_dataset(client, conversion_project, "Conversion target")
    source_id = "T" * 26
    _insert_source(app, conversion_project, source_id)
    action = client.get(f"/api/v1/projects/{conversion_project}/workflow").json()["next_action"]
    assert action["kind"] == "choose_dataset_for_conversion"
    assert action["source_id"] == source_id
    assert action["dataset_id"] is None
    assert action["action"]["route"] == f"/p/{conversion_project}/sources#source-{source_id}"
    assert dataset["id"] in {
        item["dataset_id"]
        for item in client.get(f"/api/v1/projects/{conversion_project}/workflow").json()["datasets"]
    }


@pytest.mark.parametrize(
    ("state", "event_type", "expected_phase", "expected_recovered"),
    [
        ("queued", None, None, False),
        ("running", "job.progress", "schema_census", False),
        ("running", "job.recovered", None, True),
        ("cancel_requested", None, None, False),
        ("cancelled", None, None, False),
        ("failed", None, None, False),
    ],
)
def test_conversion_job_states_are_derived_without_stale_phases(
    api_context: Any,
    state: str,
    event_type: str | None,
    expected_phase: str | None,
    expected_recovered: bool,
) -> None:
    app, client = api_context
    project_id = _create_project(client, f"Job state {state} {event_type}")
    dataset = _create_dataset(client, project_id, "Job state dataset")
    source_id = "S" * 26
    job_id = "J" * 26
    _insert_source(app, project_id, source_id)
    _insert_job(app, project_id, source_id, job_id, state, dataset_id=dataset["id"])
    if event_type is not None:
        with app.state.database.unit_of_work() as connection:
            connection.execute(
                "UPDATE jobs SET progress_json = ?, attempt = 2 WHERE id = ?",
                (
                    json.dumps(
                        {"stage": "converting", "completed": 1, "total": 3, "unit": "items"},
                        separators=(",", ":"),
                    ),
                    job_id,
                ),
            )
            repository = JobRepository()
            if event_type == "job.progress":
                repository.append_event(
                    connection,
                    job_id=job_id,
                    event_type=event_type,
                    payload={"state": "running", "stage": "converting", "phase": "schema_census"},
                    created_at="2026-12-11T00:02:00Z",
                )
            else:
                repository.append_event(
                    connection,
                    job_id=job_id,
                    event_type=event_type,
                    payload={"state": "running", "attempt": 2},
                    created_at="2026-12-11T00:02:00Z",
                )

    response = client.get(f"/api/v1/projects/{project_id}/workflow")
    assert response.status_code == 200, response.text
    workflow = response.json()
    summary = workflow["datasets"][0]
    operation = summary["latest_operation"]
    assert operation["job_id"] == job_id
    assert operation["state"] == state
    assert operation["phase"] == expected_phase
    assert operation["recovered"] is expected_recovered
    if expected_recovered:
        assert operation["stage"] is None
        source_details = next(
            stage["source_details"] for stage in workflow["stages"] if stage["stage"] == "canonical"
        )
        recovered_source_job = source_details[0]["conversion_job"]
        assert recovered_source_job["stage"] is None
        assert recovered_source_job["completed"] == 0
        assert recovered_source_job["total"] == 0
    if state in {"queued", "running", "cancel_requested"}:
        assert workflow["next_action"]["kind"] == "wait_for_job"
        if state == "queued":
            assert operation["stage"] == "queued"


def test_project_valid_version_count_uses_canonical_validity_predicate(api_context: Any) -> None:
    app, client = api_context
    project_id = _create_project(client, "Valid version count")
    invalid_dataset = _create_dataset(client, project_id, "Invalid publication")
    valid_source = "S" * 26
    invalid_source = "T" * 26
    _insert_source(app, project_id, valid_source)
    _insert_source(app, project_id, invalid_source)
    _insert_valid_version(app, project_id, valid_source)
    _insert_valid_version(
        app,
        project_id,
        invalid_source,
        job_id="K" * 26,
        version_id="L" * 26,
        artifact_id="M" * 26,
        raw_id="N" * 26,
        dataset_id=invalid_dataset["id"],
        manifest_mismatch=True,
    )

    response = client.get(f"/api/v1/projects/{project_id}")

    assert response.status_code == 200, response.text
    assert response.json()["counts"]["datasets"] == 2
    assert response.json()["counts"]["valid_versions"] == 1
