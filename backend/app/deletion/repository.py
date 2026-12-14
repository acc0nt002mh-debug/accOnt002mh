from __future__ import annotations

import json
import sqlite3
from typing import Any, cast

from app.core.canonical_json import sha256
from app.deletion.models import (
    DatasetVersionDeletionImpact,
    DeletionEventOut,
    DeletionEventType,
    DeletionOperationOut,
    DeletionOperationStage,
    DeletionState,
)


class DeletionRepository:
    def impact_closure(
        self,
        connection: sqlite3.Connection,
        *,
        project_id: str,
        dataset_id: str,
        version_id: str,
    ) -> dict[str, Any] | None:
        version = connection.execute(
            """SELECT v.id, v.project_id, v.dataset_id, v.job_id, v.version_number,
                      v.raw_text_artifact_id, v.parquet_artifact_id, d.name
               FROM dataset_versions AS v
               JOIN datasets AS d ON d.project_id = v.project_id AND d.id = v.dataset_id
               WHERE v.project_id = ? AND v.dataset_id = ? AND v.id = ?""",
            (project_id, dataset_id, version_id),
        ).fetchone()
        if version is None:
            return None

        profile_ids = tuple(
            str(row["id"])
            for row in connection.execute(
                """SELECT id FROM dataset_profiles
                   WHERE project_id = ? AND dataset_version_id = ? ORDER BY id""",
                (project_id, version_id),
            ).fetchall()
        )
        context_ids = tuple(
            str(row["id"])
            for row in connection.execute(
                """SELECT id FROM dataset_intelligence_contexts
                   WHERE project_id = ? AND dataset_version_id = ? ORDER BY id""",
                (project_id, version_id),
            ).fetchall()
        )
        artifact_ids = tuple(
            dict.fromkeys(
                str(value)
                for value in (version["raw_text_artifact_id"], version["parquet_artifact_id"])
                if value is not None
            )
        )
        artifact_rows: list[dict[str, Any]] = []
        for artifact_id in artifact_ids:
            row = connection.execute(
                """SELECT id, project_id, job_id, kind, stored_rel_path, size_bytes, owns_file,
                          (SELECT COUNT(*) FROM dataset_versions AS other
                           WHERE other.id != ? AND other.project_id = a.project_id
                             AND (other.raw_text_artifact_id = a.id
                                  OR other.parquet_artifact_id = a.id)) AS version_refs,
                          (SELECT COUNT(*) FROM artifacts AS other
                           WHERE other.id != a.id AND other.stored_rel_path = a.stored_rel_path)
                           AS artifact_path_refs,
                          (SELECT COUNT(*) FROM source_files AS s
                           WHERE s.stored_rel_path = a.stored_rel_path) AS source_path_refs,
                          (SELECT COUNT(*) FROM upload_chunks AS c
                           WHERE c.stored_rel_path = a.stored_rel_path) AS chunk_path_refs
                   FROM artifacts AS a WHERE a.project_id = ? AND a.id = ?""",
                (version_id, project_id, artifact_id),
            ).fetchone()
            if row is not None:
                artifact_rows.append(dict(row))

        delete_artifacts = tuple(row for row in artifact_rows if int(row["version_refs"]) == 0)
        file_rows = tuple(
            row
            for row in delete_artifacts
            if int(row["owns_file"]) == 1
            and int(row["artifact_path_refs"]) == 0
            and int(row["source_path_refs"]) == 0
            and int(row["chunk_path_refs"]) == 0
        )
        preserved_file_paths = {
            str(row["stored_rel_path"])
            for row in artifact_rows
            if int(row["owns_file"]) == 0
            or int(row["version_refs"]) > 0
            or int(row["artifact_path_refs"]) > 0
            or int(row["source_path_refs"]) > 0
            or int(row["chunk_path_refs"]) > 0
        }

        job_id = str(version["job_id"])
        artifact_ids_deleted = {str(row["id"]) for row in delete_artifacts}
        other_artifacts = connection.execute(
            "SELECT COUNT(*) FROM artifacts WHERE project_id = ? AND job_id = ?",
            (project_id, job_id),
        ).fetchone()[0]
        retained_artifact_count = int(other_artifacts) - len(artifact_ids_deleted)
        version_job_refs = int(
            connection.execute(
                """SELECT COUNT(*) FROM dataset_versions
                   WHERE project_id = ? AND job_id = ? AND id != ?""",
                (project_id, job_id, version_id),
            ).fetchone()[0]
        )
        upload_job_refs = int(
            connection.execute(
                "SELECT COUNT(*) FROM upload_sessions WHERE project_id = ? AND job_id = ?",
                (project_id, job_id),
            ).fetchone()[0]
        )
        delete_job = retained_artifact_count == 0 and version_job_refs == 0 and upload_job_refs == 0
        job_row = connection.execute(
            "SELECT state FROM jobs WHERE project_id = ? AND id = ?", (project_id, job_id)
        ).fetchone()
        job_state = "missing" if job_row is None else str(job_row["state"])
        anticipated_event_count = (
            2 if job_state == "running" else 1 if job_state in {"queued", "cancel_requested"} else 0
        )
        event_ids: tuple[int, ...] = ()
        if delete_job:
            event_ids = tuple(
                int(row["event_id"])
                for row in connection.execute(
                    "SELECT event_id FROM job_events WHERE job_id = ? ORDER BY event_no",
                    (job_id,),
                ).fetchall()
            )

        impact = DatasetVersionDeletionImpact(
            jobs=1 if delete_job else 0,
            job_events=len(event_ids) + (anticipated_event_count if delete_job else 0),
            profiles=len(profile_ids),
            contexts=len(context_ids),
            artifacts=len(delete_artifacts),
            owned_files=len(file_rows),
            estimated_bytes=sum(int(row["size_bytes"]) for row in file_rows),
            shared_artifacts_preserved=len(artifact_rows) - len(delete_artifacts),
            shared_files_preserved=len(preserved_file_paths),
        )
        closure = {
            "project_id": project_id,
            "dataset_id": dataset_id,
            "version_id": version_id,
            "job_id": job_id,
            "job_state": job_state,
            "anticipated_event_count": anticipated_event_count if delete_job else 0,
            "version_number": int(version["version_number"]),
            "dataset_name": str(version["name"]),
            "profile_ids": profile_ids,
            "context_ids": context_ids,
            "artifact_rows": tuple(artifact_rows),
            "delete_artifact_ids": tuple(sorted(artifact_ids_deleted)),
            "file_rows": tuple(file_rows),
            "delete_job": delete_job,
            "event_ids": event_ids,
            "impact": impact,
        }
        closure["impact_digest"] = sha256(
            {
                "project_id": project_id,
                "dataset_id": dataset_id,
                "version_id": version_id,
                "job_id": job_id,
                "version_number": int(version["version_number"]),
                "profile_ids": list(profile_ids),
                "context_ids": list(context_ids),
                "artifact_ids": list(sorted(artifact_ids_deleted)),
                "owned_path_keys": [sha256(str(row["stored_rel_path"])) for row in file_rows],
                "delete_job": delete_job,
                "event_ids": list(event_ids),
                "anticipated_event_count": closure["anticipated_event_count"],
                "impact": impact.model_dump(mode="json"),
            }
        )
        return closure

    def insert_preview(
        self,
        connection: sqlite3.Connection,
        *,
        preview_id: str,
        project_id: str,
        dataset_id: str,
        version_id: str,
        job_id: str,
        impact_digest: str,
        impact: DatasetVersionDeletionImpact,
        expires_at: str,
        created_at: str,
    ) -> None:
        connection.execute(
            """INSERT INTO deletion_operations(
                   id, project_id, target_type, target_id, dataset_id, target_job_id,
                   state, impact_digest, impact_json, expires_at, created_at
               ) VALUES (?, ?, 'dataset_version', ?, ?, ?, 'previewed', ?, ?, ?, ?)""",
            (
                preview_id,
                project_id,
                version_id,
                dataset_id,
                job_id,
                impact_digest,
                json.dumps(impact.model_dump(mode="json"), sort_keys=True, separators=(",", ":")),
                expires_at,
                created_at,
            ),
        )

    def append_event(
        self,
        connection: sqlite3.Connection,
        *,
        operation_id: str,
        event_type: str,
        state: str,
        stage: str,
        counts: dict[str, int],
        created_at: str,
    ) -> None:
        latest = connection.execute(
            "SELECT COALESCE(MAX(event_no), 0) + 1 FROM deletion_events WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        payload = {"state": state, "stage": stage, "counts": counts}
        connection.execute(
            """INSERT INTO deletion_events(
                   operation_id, event_no, event_type, payload_json, created_at
               ) VALUES (?, ?, ?, ?, ?)""",
            (
                operation_id,
                int(latest[0]),
                event_type,
                json.dumps(payload, sort_keys=True, separators=(",", ":")),
                created_at,
            ),
        )

    def operation(
        self, connection: sqlite3.Connection, project_id: str, operation_id: str
    ) -> sqlite3.Row | None:
        return cast(
            sqlite3.Row | None,
            connection.execute(
                "SELECT * FROM deletion_operations WHERE project_id = ? AND id = ?",
                (project_id, operation_id),
            ).fetchone(),
        )

    def operation_for_version(
        self,
        connection: sqlite3.Connection,
        project_id: str,
        dataset_id: str,
        version_id: str,
    ) -> sqlite3.Row | None:
        return cast(
            sqlite3.Row | None,
            connection.execute(
                """SELECT * FROM deletion_operations
                   WHERE project_id = ? AND dataset_id = ? AND target_id = ?
                     AND target_type = 'dataset_version'
                     AND state IN ('protecting', 'cleanup_pending', 'cleanup_failed', 'completed')
                   ORDER BY created_at DESC, id DESC LIMIT 1""",
                (project_id, dataset_id, version_id),
            ).fetchone(),
        )

    def events_after(
        self,
        connection: sqlite3.Connection,
        operation_id: str,
        last_event_id: int,
        *,
        limit: int = 100,
    ) -> tuple[DeletionEventOut, ...]:
        rows = connection.execute(
            """SELECT event_id, event_type, payload_json, created_at
               FROM deletion_events WHERE operation_id = ? AND event_id > ?
               ORDER BY event_id LIMIT ?""",
            (operation_id, last_event_id, limit),
        ).fetchall()
        events: list[DeletionEventOut] = []
        for row in rows:
            payload = json.loads(str(row["payload_json"]))
            events.append(
                DeletionEventOut(
                    event_id=int(row["event_id"]),
                    event_type=cast(DeletionEventType, str(row["event_type"])),
                    state=cast(DeletionState, payload["state"]),
                    stage=payload["stage"],
                    counts=payload["counts"],
                    created_at=str(row["created_at"]),
                )
            )
        return tuple(events)

    def pending_operations(self, connection: sqlite3.Connection) -> tuple[str, ...]:
        return tuple(
            str(row["id"])
            for row in connection.execute(
                """SELECT id FROM deletion_operations
                   WHERE state IN ('protecting', 'cleanup_pending', 'cleanup_failed')
                   ORDER BY created_at, id"""
            ).fetchall()
        )

    @staticmethod
    def operation_output(
        connection: sqlite3.Connection,
        row: sqlite3.Row,
    ) -> DeletionOperationOut:
        operation_id = str(row["id"])
        project_id = str(row["project_id"])
        state = cast(DeletionState, str(row["state"]))
        task_counts = connection.execute(
            """SELECT
                   SUM(CASE WHEN state IN ('pending', 'unlinking', 'failed')
                            THEN 1 ELSE 0 END) AS pending,
                   SUM(CASE WHEN state = 'done' THEN 1 ELSE 0 END) AS cleaned,
                   SUM(CASE WHEN state = 'shared' THEN 1 ELSE 0 END) AS preserved
               FROM deletion_file_tasks WHERE operation_id = ?""",
            (operation_id,),
        ).fetchone()
        latest_event = connection.execute(
            "SELECT COALESCE(MAX(event_id), 0) FROM deletion_events WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
        stage = cast(
            DeletionOperationStage,
            {
                "previewed": "review",
                "protecting": "protecting",
                "cleanup_pending": "cleaning_files",
                "cleanup_failed": "cleaning_files",
                "completed": "complete",
                "expired": "expired",
            }[state],
        )
        return DeletionOperationOut(
            operation_id=operation_id,
            target_type="dataset_version",
            state=state,
            stage=stage,
            impact=DatasetVersionDeletionImpact.model_validate(json.loads(str(row["impact_json"]))),
            files_pending=int(task_counts["pending"] or 0),
            files_cleaned=int(task_counts["cleaned"] or 0),
            files_preserved=int(task_counts["preserved"] or 0),
            failure_code=None if row["failure_code"] is None else str(row["failure_code"]),
            retry_count=int(row["retry_count"]),
            last_event_id=int(latest_event[0]),
            status_url=f"/api/v1/projects/{project_id}/deletion-operations/{operation_id}",
            events_url=f"/api/v1/projects/{project_id}/deletion-operations/{operation_id}/events",
        )
