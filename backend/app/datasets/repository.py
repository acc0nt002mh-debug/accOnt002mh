from __future__ import annotations

import json
import sqlite3
from typing import Any, cast

from app.core.canonical_json import loads
from app.datasets.models import ColumnSchema, DatasetSummary, DatasetVersion


class PublicationAttemptLost(RuntimeError):
    """The persisted Job no longer grants this attempt publication ownership."""


class PublicationCancelled(RuntimeError):
    """The Job was cancelled before its Dataset Version could be published."""


class DatasetRepository:
    def workflow_sources(
        self, connection: sqlite3.Connection, project_id: str, source_id: str | None = None
    ) -> tuple[sqlite3.Row, ...]:
        source_filter = " AND id = ?" if source_id is not None else ""
        parameters = (project_id, source_id) if source_id is not None else (project_id,)
        rows = connection.execute(
            """SELECT id, original_name, status, integrity_status, sha256, size_bytes,
                      stored_rel_path, duplicate_of, detected_format, created_at
               FROM source_files WHERE project_id = ?"""
            + source_filter
            + " ORDER BY created_at DESC, id DESC",
            parameters,
        ).fetchall()
        return cast(tuple[sqlite3.Row, ...], tuple(rows))

    def workflow_datasets(
        self, connection: sqlite3.Connection, project_id: str
    ) -> tuple[sqlite3.Row, ...]:
        rows = connection.execute(
            """SELECT d.id, d.name, d.created_at, COUNT(v.id) AS version_count
               FROM datasets AS d
               LEFT JOIN dataset_versions AS v
                 ON v.project_id = d.project_id AND v.dataset_id = d.id
               WHERE d.project_id = ?
               GROUP BY d.id, d.name, d.created_at
               ORDER BY d.created_at DESC, d.id DESC""",
            (project_id,),
        ).fetchall()
        return cast(tuple[sqlite3.Row, ...], tuple(rows))

    def workflow_profiles(
        self,
        connection: sqlite3.Connection,
        project_id: str,
        version_ids: tuple[str, ...] | None = None,
    ) -> tuple[sqlite3.Row, ...]:
        if version_ids is not None and not version_ids:
            return ()
        version_filter = (
            f" AND dataset_version_id IN ({','.join('?' for _ in version_ids)})"
            if version_ids is not None
            else ""
        )
        parameters: tuple[object, ...] = (
            (project_id, *version_ids) if version_ids is not None else (project_id,)
        )
        rows = connection.execute(
            """SELECT id, dataset_version_id, schema_version, profile_json
               FROM dataset_profiles WHERE project_id = ?"""
            + version_filter,
            parameters,
        ).fetchall()
        return cast(tuple[sqlite3.Row, ...], tuple(rows))

    def workflow_versions(
        self,
        connection: sqlite3.Connection,
        project_id: str,
        *,
        dataset_id: str | None = None,
        version_id: str | None = None,
    ) -> tuple[sqlite3.Row, ...]:
        filters = ""
        parameters: tuple[object, ...] = (project_id,)
        if dataset_id is not None:
            filters += " AND v.dataset_id = ?"
            parameters += (dataset_id,)
        if version_id is not None:
            filters += " AND v.id = ?"
            parameters += (version_id,)
        rows = connection.execute(
            """SELECT v.*, d.id AS dataset_record_id,
                      d.project_id AS dataset_project_id,
                      p.sha256 AS parquet_sha256, p.size_bytes AS parquet_size_bytes,
                      s.status AS source_status, s.sha256 AS source_record_sha256,
                      s.size_bytes AS source_size_bytes, s.stored_rel_path AS source_rel_path,
                      j.id AS conversion_job_id, j.project_id AS conversion_job_project_id,
                      j.source_id AS conversion_job_source_id,
                      j.kind AS conversion_job_kind, j.state AS conversion_job_state,
                       j.result_json AS conversion_job_result_json,
                      json_extract(j.payload_json, '$.dataset_id') AS conversion_job_dataset_id,
                      p.id AS parquet_record_id,
                      p.project_id AS parquet_project_id, p.source_id AS parquet_source_id,
                      p.job_id AS parquet_job_id, p.kind AS parquet_kind,
                      p.stored_rel_path AS parquet_rel_path, p.state AS parquet_state,
                      p.owns_file AS parquet_owns_file,
                      r.id AS raw_record_id,
                      r.project_id AS raw_project_id, r.source_id AS raw_source_id,
                      r.job_id AS raw_job_id, r.kind AS raw_kind,
                      r.stored_rel_path AS raw_rel_path, r.size_bytes AS raw_size_bytes,
                      r.sha256 AS raw_sha256, r.state AS raw_state, r.owns_file AS raw_owns_file
               FROM dataset_versions AS v
               LEFT JOIN datasets AS d
                 ON d.project_id = v.project_id AND d.id = v.dataset_id
               LEFT JOIN source_files AS s
                 ON s.project_id = v.project_id AND s.id = v.source_id
               LEFT JOIN jobs AS j
                 ON j.project_id = v.project_id AND j.id = v.job_id
               LEFT JOIN artifacts AS p
                 ON p.project_id = v.project_id AND p.id = v.parquet_artifact_id
               LEFT JOIN artifacts AS r
                 ON r.project_id = v.project_id AND r.id = v.raw_text_artifact_id
                WHERE v.project_id = ?"""
            + filters
            + """
               ORDER BY v.source_id, v.version_number DESC, v.id""",
            parameters,
        ).fetchall()
        return cast(tuple[sqlite3.Row, ...], tuple(rows))

    def workflow_conversion_jobs(
        self, connection: sqlite3.Connection, project_id: str
    ) -> tuple[sqlite3.Row, ...]:
        rows = connection.execute(
            """SELECT j.id, j.source_id, j.state, j.created_at, j.updated_at, j.progress_json,
                      j.error_code,
                      json_extract(j.payload_json, '$.dataset_id') AS dataset_id,
                      (SELECT e.payload_json FROM job_events AS e
                       WHERE e.job_id = j.id AND e.event_type = 'job.failed'
                       ORDER BY e.event_no DESC LIMIT 1) AS failure_payload_json,
                       (SELECT e.event_type FROM job_events AS e
                        WHERE e.job_id = j.id AND e.event_type IN
                              ('job.started', 'job.recovered', 'job.progress')
                        ORDER BY e.event_no DESC LIMIT 1) AS phase_event_type,
                       (SELECT e.payload_json FROM job_events AS e
                       WHERE e.job_id = j.id AND e.event_type IN
                             ('job.started', 'job.recovered', 'job.progress')
                       ORDER BY e.event_no DESC LIMIT 1) AS phase_payload_json
               FROM jobs AS j
               WHERE j.project_id = ? AND j.kind = 'source_conversion'
               ORDER BY j.created_at DESC, j.id DESC""",
            (project_id,),
        ).fetchall()
        return cast(tuple[sqlite3.Row, ...], tuple(rows))

    def workflow_project_jobs(
        self, connection: sqlite3.Connection, project_id: str
    ) -> tuple[sqlite3.Row, ...]:
        rows = connection.execute(
            """SELECT j.id, j.kind, j.source_id, j.state, j.created_at, j.updated_at,
                      j.progress_json, j.error_code,
                      json_extract(j.payload_json, '$.dataset_id') AS dataset_id,
                      (SELECT e.payload_json FROM job_events AS e
                       WHERE e.job_id = j.id AND e.event_type = 'job.failed'
                       ORDER BY e.event_no DESC LIMIT 1) AS failure_payload_json,
                      (SELECT e.event_type FROM job_events AS e
                       WHERE e.job_id = j.id AND e.event_type IN
                             ('job.started', 'job.recovered', 'job.progress')
                       ORDER BY e.event_no DESC LIMIT 1) AS phase_event_type,
                      (SELECT e.payload_json FROM job_events AS e
                       WHERE e.job_id = j.id AND e.event_type IN
                             ('job.started', 'job.recovered', 'job.progress')
                       ORDER BY e.event_no DESC LIMIT 1) AS phase_payload_json
               FROM jobs AS j
               WHERE j.project_id = ? AND j.kind IN ('source_upload', 'source_conversion')
               ORDER BY j.created_at DESC, j.id DESC""",
            (project_id,),
        ).fetchall()
        return cast(tuple[sqlite3.Row, ...], tuple(rows))

    def insert_pending_artifacts(
        self,
        connection: sqlite3.Connection,
        *,
        project_id: str,
        source_id: str,
        job_id: str,
        worker_id: str,
        fencing_token: int,
        checked_at: str,
        artifacts: tuple[dict[str, Any], ...],
        created_at: str,
    ) -> None:
        if not connection.in_transaction:
            raise RuntimeError("Pending artifact registration requires an open transaction.")
        self._require_active_attempt(
            connection,
            project_id=project_id,
            source_id=source_id,
            job_id=job_id,
            worker_id=worker_id,
            fencing_token=fencing_token,
            checked_at=checked_at,
        )
        for artifact in artifacts:
            connection.execute(
                """
                INSERT INTO artifacts(
                    id, project_id, source_id, job_id, kind, stored_rel_path,
                    size_bytes, sha256, state, owns_file, attempt_fencing_token, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'publishing', ?, ?, ?)
                """,
                (
                    artifact["id"],
                    project_id,
                    source_id,
                    job_id,
                    artifact["kind"],
                    artifact["stored_rel_path"],
                    artifact["size_bytes"],
                    artifact["sha256"],
                    int(artifact.get("owns_file", True)),
                    fencing_token,
                    created_at,
                ),
            )

    def pending_artifacts_for_attempt(
        self,
        connection: sqlite3.Connection,
        project_id: str,
        job_id: str,
        fencing_token: int,
    ) -> tuple[sqlite3.Row, ...]:
        return tuple(
            cast(
                tuple[sqlite3.Row, ...],
                connection.execute(
                    """SELECT id, project_id, job_id, attempt_fencing_token, cleanup_in_progress,
                              kind, stored_rel_path, sha256, size_bytes, owns_file
                       FROM artifacts WHERE project_id = ? AND job_id = ?
                         AND attempt_fencing_token = ? AND state = 'publishing' ORDER BY id""",
                    (project_id, job_id, fencing_token),
                ).fetchall(),
            )
        )

    def pending_attempts_for_job(
        self, connection: sqlite3.Connection, project_id: str, job_id: str
    ) -> tuple[int, ...]:
        rows = connection.execute(
            """SELECT DISTINCT attempt_fencing_token FROM artifacts
               WHERE project_id = ? AND job_id = ? AND state = 'publishing'
               ORDER BY attempt_fencing_token""",
            (project_id, job_id),
        ).fetchall()
        return tuple(int(row["attempt_fencing_token"]) for row in rows)

    def stale_pending_attempts(
        self, connection: sqlite3.Connection, checked_at: str
    ) -> tuple[tuple[str, str, int], ...]:
        rows = connection.execute(
            """SELECT DISTINCT a.project_id, a.job_id, a.attempt_fencing_token
               FROM artifacts AS a
               JOIN jobs AS j ON j.project_id = a.project_id AND j.id = a.job_id
               WHERE a.state = 'publishing'
                 AND (a.cleanup_in_progress = 1
                      OR a.attempt_fencing_token != j.fencing_token
                      OR j.state NOT IN ('running', 'cancel_requested')
                      OR j.lease_expires_at <= ?)
               ORDER BY a.project_id, a.job_id, a.attempt_fencing_token""",
            (checked_at,),
        ).fetchall()
        return tuple(
            (str(row["project_id"]), str(row["job_id"]), int(row["attempt_fencing_token"]))
            for row in rows
        )

    def claim_pending_artifact_cleanup(
        self,
        connection: sqlite3.Connection,
        *,
        project_id: str,
        job_id: str,
        artifact_id: str,
        fencing_token: int,
        checked_at: str,
        stale_only: bool,
    ) -> sqlite3.Row | None:
        if not connection.in_transaction:
            raise RuntimeError("Pending artifact cleanup requires an open transaction.")
        stale_guard = (
            """
            AND EXISTS (
                SELECT 1 FROM jobs AS j
                WHERE j.project_id = artifacts.project_id AND j.id = artifacts.job_id
                  AND (artifacts.cleanup_in_progress = 1
                       OR j.fencing_token != artifacts.attempt_fencing_token
                       OR j.state NOT IN ('running', 'cancel_requested')
                       OR j.lease_expires_at <= ?)
            )
        """
            if stale_only
            else ""
        )
        query_params: tuple[Any, ...] = (project_id, job_id, artifact_id, fencing_token)
        if stale_only:
            query_params += (checked_at,)
        row = cast(
            sqlite3.Row | None,
            connection.execute(
                """SELECT id, project_id, job_id, attempt_fencing_token, cleanup_in_progress,
                      kind, stored_rel_path, sha256, size_bytes, owns_file
               FROM artifacts WHERE project_id = ? AND job_id = ? AND id = ?
                 AND attempt_fencing_token = ? AND state = 'publishing' """
                + stale_guard,
                query_params,
            ).fetchone(),
        )
        if row is None:
            return None
        if int(row["cleanup_in_progress"]) == 0:
            cursor = connection.execute(
                """UPDATE artifacts SET cleanup_in_progress = 1
                   WHERE project_id = ? AND job_id = ? AND id = ?
                     AND attempt_fencing_token = ? AND state = 'publishing'
                     AND cleanup_in_progress = 0 """
                + stale_guard,
                query_params,
            )
            if cursor.rowcount != 1:
                return None
        return row

    def delete_cleaned_pending_artifact(
        self,
        connection: sqlite3.Connection,
        *,
        project_id: str,
        job_id: str,
        artifact_id: str,
        fencing_token: int,
    ) -> bool:
        if not connection.in_transaction:
            raise RuntimeError("Pending artifact cleanup requires an open transaction.")
        cursor = connection.execute(
            """DELETE FROM artifacts WHERE project_id = ? AND job_id = ? AND id = ?
                 AND attempt_fencing_token = ? AND state = 'publishing'
                 AND cleanup_in_progress = 1""",
            (project_id, job_id, artifact_id, fencing_token),
        )
        return cursor.rowcount == 1

    def publish_version(
        self,
        connection: sqlite3.Connection,
        *,
        project_id: str,
        source_id: str,
        job_id: str,
        worker_id: str,
        fencing_token: int,
        checked_at: str,
        dataset_id: str,
        version_id: str,
        raw_artifact_id: str | None,
        parquet_artifact_id: str,
        source_sha256: str,
        row_count: int,
        schema: tuple[ColumnSchema, ...],
        manifest: dict[str, Any],
        profile_id: str,
        profile: dict[str, Any],
        context_id: str,
        context: dict[str, Any],
        created_at: str,
    ) -> DatasetVersion:
        if not connection.in_transaction:
            raise RuntimeError("Dataset Version publication requires an open transaction.")
        existing = self.version_for_job(connection, project_id, job_id)
        if existing is not None:
            if existing.dataset_id != dataset_id:
                raise PublicationAttemptLost("Job Dataset identity changed before publication.")
            return existing

        self._require_active_attempt(
            connection,
            project_id=project_id,
            source_id=source_id,
            job_id=job_id,
            worker_id=worker_id,
            fencing_token=fencing_token,
            checked_at=checked_at,
        )

        dataset = connection.execute(
            """SELECT d.id FROM datasets AS d
               JOIN jobs AS j ON j.project_id = d.project_id AND j.id = ?
               WHERE d.project_id = ? AND d.id = ?
                 AND j.kind = 'source_conversion'
                 AND json_extract(j.payload_json, '$.dataset_id') = d.id""",
            (job_id, project_id, dataset_id),
        ).fetchone()
        if dataset is None:
            raise PublicationAttemptLost("Job Dataset identity is no longer valid.")
        intelligence_context = dict(context)
        intelligence_context["dataset_id"] = dataset_id

        version_row = connection.execute(
            """SELECT last_version_number + 1 AS next_version
               FROM dataset_version_sequences WHERE project_id = ? AND dataset_id = ?""",
            (project_id, dataset_id),
        ).fetchone()
        if version_row is None:
            raise PublicationAttemptLost("Dataset Version sequence is unavailable.")
        version_number = int(version_row["next_version"])
        for artifact_id, expected_kind in (
            (raw_artifact_id, "raw_text_parquet"),
            (parquet_artifact_id, "typed_parquet"),
        ):
            if artifact_id is None:
                continue
            updated = connection.execute(
                """UPDATE artifacts SET state = 'published'
                   WHERE project_id = ? AND source_id = ? AND job_id = ? AND id = ?
                     AND kind = ? AND attempt_fencing_token = ? AND state = 'publishing'""",
                (
                    project_id,
                    source_id,
                    job_id,
                    artifact_id,
                    expected_kind,
                    fencing_token,
                ),
            )
            if updated.rowcount != 1:
                raise RuntimeError("Validated conversion artifacts could not be published.")
        connection.execute(
            """INSERT INTO dataset_versions(
                id, project_id, dataset_id, source_id, job_id, version_number,
                raw_text_artifact_id, parquet_artifact_id, source_sha256,
                row_count, column_count, schema_json, conversion_manifest_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                version_id,
                project_id,
                dataset_id,
                source_id,
                job_id,
                version_number,
                raw_artifact_id,
                parquet_artifact_id,
                source_sha256,
                row_count,
                len(schema),
                json.dumps(
                    [item.model_dump(mode="json") for item in schema],
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                    allow_nan=False,
                ),
                json.dumps(
                    manifest,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                    allow_nan=False,
                ),
                created_at,
            ),
        )
        version = self.version_for_job(connection, project_id, job_id)
        if version is None:
            raise RuntimeError("Published Dataset Version could not be read.")
        connection.execute(
            """INSERT INTO dataset_profiles(
                id, project_id, dataset_version_id, schema_version, profile_json, created_at
            ) VALUES (?, ?, ?, 1, ?, ?)""",
            (
                profile_id,
                project_id,
                version.id,
                json.dumps(
                    profile,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                    allow_nan=False,
                ),
                created_at,
            ),
        )
        connection.execute(
            """INSERT INTO dataset_intelligence_contexts(
                id, project_id, dataset_version_id, schema_version, policy_version,
                context_json, created_at
            ) VALUES (?, ?, ?, 1, 1, ?, ?)""",
            (
                context_id,
                project_id,
                version.id,
                json.dumps(
                    intelligence_context,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                    allow_nan=False,
                ),
                created_at,
            ),
        )
        return version

    @staticmethod
    def _require_active_attempt(
        connection: sqlite3.Connection,
        *,
        project_id: str,
        source_id: str,
        job_id: str,
        worker_id: str,
        fencing_token: int,
        checked_at: str,
    ) -> None:
        row = connection.execute(
            """SELECT source_id, state, fencing_token, lease_owner, lease_expires_at
               FROM jobs WHERE project_id = ? AND id = ?""",
            (project_id, job_id),
        ).fetchone()
        if row is None or str(row["source_id"]) != source_id:
            raise PublicationAttemptLost("Job source ownership changed before publication.")
        if str(row["state"]) == "cancel_requested":
            raise PublicationCancelled("Job cancellation was requested before publication.")
        if (
            str(row["state"]) != "running"
            or int(row["fencing_token"]) != fencing_token
            or row["lease_owner"] != worker_id
            or row["lease_expires_at"] is None
            or str(row["lease_expires_at"]) <= checked_at
        ):
            raise PublicationAttemptLost("Job lease ownership changed before publication.")

    def version_for_job(
        self, connection: sqlite3.Connection, project_id: str, job_id: str
    ) -> DatasetVersion | None:
        row = connection.execute(
            """SELECT v.*, p.sha256 AS parquet_sha256, p.size_bytes AS parquet_size_bytes
               FROM dataset_versions AS v
               JOIN artifacts AS p ON p.project_id = v.project_id
                 AND p.id = v.parquet_artifact_id AND p.state = 'published'
               WHERE v.project_id = ? AND v.job_id = ?""",
            (project_id, job_id),
        ).fetchone()
        return None if row is None else self._version(row)

    def get_version(
        self,
        connection: sqlite3.Connection,
        project_id: str,
        version_id: str,
        dataset_id: str | None = None,
    ) -> DatasetVersion | None:
        dataset_filter = " AND v.dataset_id = ?" if dataset_id is not None else ""
        parameters = (
            (project_id, version_id, dataset_id)
            if dataset_id is not None
            else (
                project_id,
                version_id,
            )
        )
        row = connection.execute(
            """SELECT v.*, p.sha256 AS parquet_sha256, p.size_bytes AS parquet_size_bytes
               FROM dataset_versions AS v
               JOIN artifacts AS p ON p.project_id = v.project_id
                 AND p.id = v.parquet_artifact_id AND p.state = 'published'
               WHERE v.project_id = ? AND v.id = ?"""
            + dataset_filter,
            parameters,
        ).fetchone()
        return None if row is None else self._version(row)

    def list_datasets(
        self, connection: sqlite3.Connection, project_id: str
    ) -> tuple[DatasetSummary, ...]:
        rows = connection.execute(
            """SELECT d.id, d.project_id, d.name, d.description, d.created_at,
                      COUNT(v.id) AS version_count
               FROM datasets AS d
               LEFT JOIN dataset_versions AS v ON v.dataset_id = d.id
               WHERE d.project_id = ?
               GROUP BY d.id, d.project_id, d.name, d.description, d.created_at
               ORDER BY d.name_key, d.created_at, d.id""",
            (project_id,),
        ).fetchall()
        return tuple(
            DatasetSummary(
                id=str(row["id"]),
                project_id=str(row["project_id"]),
                name=str(row["name"]),
                description=None if row["description"] is None else str(row["description"]),
                created_at=str(row["created_at"]),
                version_count=int(row["version_count"]),
            )
            for row in rows
        )

    def get_dataset(
        self, connection: sqlite3.Connection, project_id: str, dataset_id: str
    ) -> DatasetSummary | None:
        row = connection.execute(
            """SELECT d.id, d.project_id, d.name, d.description, d.created_at,
                      COUNT(v.id) AS version_count
               FROM datasets AS d
               LEFT JOIN dataset_versions AS v ON v.dataset_id = d.id
               WHERE d.project_id = ? AND d.id = ?
               GROUP BY d.id, d.project_id, d.name, d.description, d.created_at""",
            (project_id, dataset_id),
        ).fetchone()
        if row is None:
            return None
        return DatasetSummary(
            id=str(row["id"]),
            project_id=str(row["project_id"]),
            name=str(row["name"]),
            description=None if row["description"] is None else str(row["description"]),
            created_at=str(row["created_at"]),
            version_count=int(row["version_count"]),
        )

    def create_dataset(
        self,
        connection: sqlite3.Connection,
        *,
        dataset_id: str,
        project_id: str,
        name: str,
        name_key: str,
        description: str | None,
        created_at: str,
    ) -> DatasetSummary:
        connection.execute(
            """INSERT INTO datasets(id, project_id, name, name_key, description, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (dataset_id, project_id, name, name_key, description, created_at),
        )
        result = self.get_dataset(connection, project_id, dataset_id)
        if result is None:
            raise RuntimeError("Created Dataset could not be read in its transaction.")
        return result

    def list_versions(
        self, connection: sqlite3.Connection, project_id: str, dataset_id: str
    ) -> tuple[DatasetVersion, ...] | None:
        dataset_exists = connection.execute(
            "SELECT 1 FROM datasets WHERE project_id = ? AND id = ?",
            (project_id, dataset_id),
        ).fetchone()
        if dataset_exists is None:
            return None
        rows = connection.execute(
            """SELECT v.*, p.sha256 AS parquet_sha256, p.size_bytes AS parquet_size_bytes
               FROM dataset_versions AS v
               JOIN artifacts AS p ON p.project_id = v.project_id
                 AND p.id = v.parquet_artifact_id AND p.state = 'published'
               WHERE v.project_id = ? AND v.dataset_id = ?
               ORDER BY v.version_number DESC, v.id""",
            (project_id, dataset_id),
        ).fetchall()
        return tuple(self._version(row) for row in rows)

    def version_detail(
        self,
        connection: sqlite3.Connection,
        project_id: str,
        dataset_id: str,
        version_id: str,
    ) -> dict[str, Any] | None:
        version = self.get_version(connection, project_id, version_id, dataset_id)
        if version is None:
            return None
        profile_row = connection.execute(
            """SELECT profile_json FROM dataset_profiles
               WHERE project_id = ? AND dataset_version_id = ?""",
            (project_id, version_id),
        ).fetchone()
        context_row = connection.execute(
            """SELECT context_json FROM dataset_intelligence_contexts
               WHERE project_id = ? AND dataset_version_id = ?""",
            (project_id, version_id),
        ).fetchone()
        if profile_row is None or context_row is None:
            raise RuntimeError("Published Dataset Version metadata is incomplete.")
        return {
            "version": version,
            "profile": cast(dict[str, Any], loads(str(profile_row["profile_json"]))),
        }

    def intelligence_context(
        self,
        connection: sqlite3.Connection,
        project_id: str,
        dataset_id: str,
        version_id: str,
    ) -> dict[str, Any] | None:
        if self.get_version(connection, project_id, version_id, dataset_id) is None:
            return None
        row = connection.execute(
            """SELECT context_json FROM dataset_intelligence_contexts
               WHERE project_id = ? AND dataset_version_id = ?""",
            (project_id, version_id),
        ).fetchone()
        if row is None:
            return None
        return cast(dict[str, Any], loads(str(row["context_json"])))

    @staticmethod
    def _version(row: sqlite3.Row) -> DatasetVersion:
        schema_value = loads(str(row["schema_json"]))
        manifest = loads(str(row["conversion_manifest_json"]))
        return DatasetVersion.model_validate(
            {
                "id": str(row["id"]),
                "project_id": str(row["project_id"]),
                "dataset_id": str(row["dataset_id"]),
                "source_id": str(row["source_id"]),
                "version_number": int(row["version_number"]),
                "row_count": int(row["row_count"]),
                "column_count": int(row["column_count"]),
                "source_sha256": str(row["source_sha256"]),
                "raw_text_artifact_id": (
                    None
                    if row["raw_text_artifact_id"] is None
                    else str(row["raw_text_artifact_id"])
                ),
                "parquet_artifact_id": str(row["parquet_artifact_id"]),
                "parquet_sha256": str(row["parquet_sha256"]),
                "parquet_size_bytes": int(row["parquet_size_bytes"]),
                "columns": tuple(ColumnSchema.model_validate(item) for item in schema_value),
                "conversion_manifest": cast(dict[str, Any], manifest),
                "created_at": str(row["created_at"]),
            }
        )
