from __future__ import annotations

import json
import logging
import re
import sqlite3
from typing import Any, cast, get_args

from app.core.canonical_json import loads
from app.jobs.models import (
    JobErrorCategory,
    JobEvent,
    JobKind,
    JobPhase,
    JobProgress,
    JobRecord,
    JobStage,
    JobState,
    ProgressUnit,
)

JOB_ERROR_CODE_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_JOB_PHASES = frozenset(get_args(JobPhase))
_JOB_ERROR_CATEGORIES = frozenset(get_args(JobErrorCategory))
_JOB_STAGES = frozenset(get_args(JobStage))
_PROGRESS_UNITS = frozenset(get_args(ProgressUnit))
_EVENT_STATES = {
    "job.queued": frozenset({"queued"}),
    "job.started": frozenset({"running"}),
    "job.recovered": frozenset({"running", "cancel_requested"}),
    "job.progress": frozenset({"running"}),
    "job.cancel_requested": frozenset({"cancel_requested"}),
    "job.cancelled": frozenset({"cancelled"}),
    "job.succeeded": frozenset({"succeeded"}),
    "job.failed": frozenset({"failed"}),
}
_EVENT_PAYLOAD_SHAPES = {
    "job.queued": frozenset({"state", "stage"}),
    "job.started": frozenset({"state", "attempt"}),
    "job.recovered": frozenset({"state", "attempt"}),
    "job.cancel_requested": frozenset({"state"}),
    "job.cancelled": frozenset({"state"}),
    "job.succeeded": frozenset({"state"}),
}
_PROGRESS_COUNTER_FIELDS = frozenset({"state", "stage", "completed", "total", "unit"})
_PROGRESS_PHASE_FIELDS = frozenset({"state", "stage", "phase"})
_FAILED_REQUIRED_FIELDS = frozenset({"state", "error_code"})


def _validate_event_payload(event_type: object, payload: object) -> None:
    """Validate an event against the exact shapes emitted by current Job producers."""
    if type(event_type) is not str or event_type not in _EVENT_STATES or type(payload) is not dict:
        raise ValueError("Job event payload is invalid.")
    if any(type(key) is not str for key in payload):
        raise ValueError("Job event payload is invalid.")

    keys = frozenset(payload)
    if event_type == "job.progress":
        if keys not in {_PROGRESS_COUNTER_FIELDS, _PROGRESS_PHASE_FIELDS}:
            raise ValueError("Job event payload is invalid.")
    elif event_type == "job.failed":
        if not _FAILED_REQUIRED_FIELDS.issubset(keys) or not keys.issubset(
            _FAILED_REQUIRED_FIELDS | {"failure_stage", "error_category"}
        ):
            raise ValueError("Job event payload is invalid.")
    elif keys != _EVENT_PAYLOAD_SHAPES[event_type]:
        raise ValueError("Job event payload is invalid.")

    state = payload.get("state")
    if type(state) is not str or state not in _EVENT_STATES[event_type]:
        raise ValueError("Job event payload is invalid.")

    if "stage" in payload:
        stage = payload["stage"]
        if type(stage) is not str or stage not in _JOB_STAGES:
            raise ValueError("Job event payload is invalid.")
        if event_type == "job.queued" and stage != "queued":
            raise ValueError("Job event payload is invalid.")

    if "attempt" in payload:
        attempt = payload["attempt"]
        if type(attempt) is not int or attempt < 1:
            raise ValueError("Job event payload is invalid.")

    for counter in ("completed", "total"):
        if counter in payload:
            value = payload[counter]
            if type(value) is not int or value < 0:
                raise ValueError("Job event payload is invalid.")

    if "unit" in payload:
        unit = payload["unit"]
        if type(unit) is not str or unit not in _PROGRESS_UNITS:
            raise ValueError("Job event payload is invalid.")

    for phase_field in ("phase", "failure_stage"):
        if phase_field in payload:
            phase = payload[phase_field]
            if type(phase) is not str or phase not in _JOB_PHASES:
                raise ValueError("Job event payload is invalid.")

    if "error_category" in payload:
        category = payload["error_category"]
        if type(category) is not str or category not in _JOB_ERROR_CATEGORIES:
            raise ValueError("Job event payload is invalid.")

    if "error_code" in payload:
        error_code = payload["error_code"]
        if type(error_code) is not str or not JOB_ERROR_CODE_PATTERN.fullmatch(error_code):
            raise ValueError("Job event payload is invalid.")


_LOGGER = logging.getLogger("xagenticdb.jobs.events")


class JobRepository:
    def create(
        self,
        connection: sqlite3.Connection,
        *,
        job_id: str,
        project_id: str,
        source_id: str,
        kind: str,
        idempotency_key: str | None,
        idempotency_path: str | None,
        request_hash: str,
        idempotency_expires_at: str | None,
        payload: dict[str, Any],
        created_at: str,
    ) -> None:
        connection.execute(
            """
            INSERT INTO jobs (
                id, project_id, source_id, kind, state, idempotency_key,
                idempotency_method, idempotency_path, request_hash,
                idempotency_expires_at, payload_json, progress_json,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job_id,
                project_id,
                source_id,
                kind,
                idempotency_key,
                "POST" if idempotency_key is not None else None,
                idempotency_path,
                request_hash,
                idempotency_expires_at,
                json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False),
                '{"stage":"queued","completed":0,"total":0,"unit":"items"}',
                created_at,
                created_at,
            ),
        )

    def find_idempotent(
        self,
        connection: sqlite3.Connection,
        *,
        key: str,
        path: str,
    ) -> JobRecord | None:
        row = connection.execute(
            """
            SELECT * FROM jobs
            WHERE idempotency_key = ? AND idempotency_method = 'POST' AND idempotency_path = ?
            """,
            (key, path),
        ).fetchone()
        return None if row is None else self._record(connection, row)

    def release_idempotency_key(self, connection: sqlite3.Connection, job_id: str) -> None:
        connection.execute(
            """
            UPDATE jobs SET idempotency_key = NULL, idempotency_method = NULL,
                            idempotency_path = NULL
            WHERE id = ?
            """,
            (job_id,),
        )

    def get(self, connection: sqlite3.Connection, project_id: str, job_id: str) -> JobRecord | None:
        row = connection.execute(
            "SELECT * FROM jobs WHERE id = ? AND project_id = ?",
            (job_id, project_id),
        ).fetchone()
        return None if row is None else self._record(connection, row)

    def get_by_id(self, connection: sqlite3.Connection, job_id: str) -> JobRecord | None:
        row = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return None if row is None else self._record(connection, row)

    def list_for_project(
        self, connection: sqlite3.Connection, project_id: str, limit: int
    ) -> tuple[JobRecord, ...]:
        rows = connection.execute(
            "SELECT * FROM jobs WHERE project_id = ? ORDER BY created_at DESC, id DESC LIMIT ?",
            (project_id, limit),
        ).fetchall()
        return tuple(self._record(connection, row) for row in rows)

    def append_event(
        self,
        connection: sqlite3.Connection,
        *,
        job_id: str,
        event_type: str,
        payload: dict[str, str | int | bool | None],
        created_at: str,
    ) -> int:
        _validate_event_payload(event_type, payload)
        row = connection.execute(
            "SELECT COALESCE(MAX(event_no), 0) + 1 AS next_no FROM job_events WHERE job_id = ?",
            (job_id,),
        ).fetchone()
        event_no = int(row["next_no"])
        cursor = connection.execute(
            """
            INSERT INTO job_events(job_id, event_no, event_type, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                job_id,
                event_no,
                event_type,
                json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False),
                created_at,
            ),
        )
        # The public SSE ID is per-job and therefore contiguous even when other jobs append.
        persisted_event_no = event_no if cursor.lastrowid is not None else event_no
        _LOGGER.info(
            "Job event written; job_id=%s event_id=%s event_type=%s",
            job_id,
            persisted_event_no,
            event_type,
        )
        return persisted_event_no

    def events_after(
        self,
        connection: sqlite3.Connection,
        *,
        job_id: str,
        after_event_id: int,
        limit: int = 200,
    ) -> tuple[JobEvent, ...]:
        rows = connection.execute(
            """
            SELECT event_no, event_type, payload_json, created_at
            FROM job_events WHERE job_id = ? AND event_no > ?
            ORDER BY event_no LIMIT ?
            """,
            (job_id, after_event_id, limit),
        ).fetchall()
        events: list[JobEvent] = []
        for row in rows:
            event_type = row["event_type"]
            payload = loads(str(row["payload_json"]))
            _validate_event_payload(event_type, payload)
            events.append(
                JobEvent(
                    event_id=int(row["event_no"]),
                    event_type=cast(str, event_type),
                    payload=cast(dict[str, str | int | bool | None], payload),
                    created_at=str(row["created_at"]),
                )
            )
        return tuple(events)

    def event_bounds(self, connection: sqlite3.Connection, job_id: str) -> tuple[int, int]:
        row = connection.execute(
            "SELECT MIN(event_no) AS first_event, MAX(event_no) AS last_event "
            "FROM job_events WHERE job_id = ?",
            (job_id,),
        ).fetchone()
        return int(row["first_event"] or 0), int(row["last_event"] or 0)

    def claimable(self, connection: sqlite3.Connection, now: str) -> sqlite3.Row | None:
        row = connection.execute(
            """
            SELECT id, state, attempt, fencing_token
            FROM jobs
            WHERE (state = 'queued'
               OR (state IN ('running', 'cancel_requested') AND lease_expires_at <= ?))
              AND NOT EXISTS (
                  SELECT 1 FROM deletion_scope_barriers AS b
                  WHERE b.active = 1 AND b.target_job_id = jobs.id
              )
              AND NOT EXISTS (
                  SELECT 1
                  FROM deletion_scope_barriers AS b
                  JOIN dataset_versions AS v
                    ON v.project_id = b.project_id AND v.id = b.target_id
                  WHERE b.active = 1 AND b.project_id = jobs.project_id
                    AND b.dataset_id = json_extract(jobs.payload_json, '$.dataset_id')
                    AND v.source_id = jobs.source_id
              )
            ORDER BY created_at, id
            LIMIT 1
            """,
            (now,),
        ).fetchone()
        return cast(sqlite3.Row | None, row)

    def claim(
        self,
        connection: sqlite3.Connection,
        *,
        job_id: str,
        worker_id: str,
        lease_expires_at: str,
        heartbeat_at: str,
        attempt: int,
        fencing_token: int,
        started_at: str,
        updated_at: str,
    ) -> None:
        connection.execute(
            """
            UPDATE jobs SET state = CASE WHEN state = 'queued' THEN 'running' ELSE state END,
                lease_owner = ?, lease_expires_at = ?, heartbeat_at = ?, attempt = ?,
                fencing_token = ?, started_at = COALESCE(started_at, ?), updated_at = ?
            WHERE id = ?
            """,
            (
                worker_id,
                lease_expires_at,
                heartbeat_at,
                attempt,
                fencing_token,
                started_at,
                updated_at,
                job_id,
            ),
        )

    def update_job(
        self,
        connection: sqlite3.Connection,
        *,
        job_id: str,
        fencing_token: int,
        values: dict[str, object],
    ) -> bool:
        allowed = {
            "state",
            "progress_json",
            "result_json",
            "error_code",
            "lease_owner",
            "lease_expires_at",
            "heartbeat_at",
            "cancel_requested_at",
            "updated_at",
            "finished_at",
        }
        if not values or not set(values).issubset(allowed):
            raise ValueError("Job update fields are invalid.")
        assignments = ", ".join(f"{name} = ?" for name in values)
        cursor = connection.execute(
            f"UPDATE jobs SET {assignments} WHERE id = ? AND fencing_token = ?",
            (*values.values(), job_id, fencing_token),
        )
        return cursor.rowcount == 1

    def request_cancel(
        self,
        connection: sqlite3.Connection,
        *,
        job_id: str,
        project_id: str,
        now: str,
    ) -> JobRecord | None:
        job = self.get(connection, project_id, job_id)
        if job is None or job.state in ("succeeded", "failed", "cancelled", "cancel_requested"):
            return job
        state = "cancelled" if job.state == "queued" else "cancel_requested"
        values: dict[str, object] = {"state": state, "updated_at": now}
        if state == "cancelled":
            values.update(lease_owner=None, lease_expires_at=None, finished_at=now)
        else:
            values["cancel_requested_at"] = now
        connection.execute(
            "UPDATE jobs SET "
            + ", ".join(f"{key} = ?" for key in values)
            + " WHERE id = ? AND project_id = ?",
            (*values.values(), job_id, project_id),
        )
        return self.get(connection, project_id, job_id)

    def _record(self, connection: sqlite3.Connection, row: sqlite3.Row) -> JobRecord:
        job_id = str(row["id"])
        _first_event, last_event = self.event_bounds(connection, job_id)
        phase_row = connection.execute(
            """SELECT payload_json FROM job_events
               WHERE job_id = ? AND event_type = 'job.progress'
                 AND json_extract(payload_json, '$.phase') IS NOT NULL
                 AND event_no > COALESCE((
                     SELECT MAX(event_no) FROM job_events
                     WHERE job_id = ? AND event_type IN ('job.started', 'job.recovered')
                 ), 0)
               ORDER BY event_no DESC LIMIT 1""",
            (job_id, job_id),
        ).fetchone()
        failure_row = connection.execute(
            """SELECT payload_json FROM job_events
               WHERE job_id = ? AND event_type = 'job.failed'
               ORDER BY event_no DESC LIMIT 1""",
            (job_id,),
        ).fetchone()
        phase_payload = {} if phase_row is None else loads(str(phase_row["payload_json"]))
        failure_payload = {} if failure_row is None else loads(str(failure_row["payload_json"]))
        phase = phase_payload.get("phase")
        failure_stage = failure_payload.get("failure_stage")
        error_category = failure_payload.get("error_category")
        if phase not in _JOB_PHASES:
            phase = None
        if failure_stage not in _JOB_PHASES:
            failure_stage = None
        if error_category not in _JOB_ERROR_CATEGORIES:
            error_category = None
        return JobRecord(
            id=str(row["id"]),
            project_id=str(row["project_id"]),
            source_id=str(row["source_id"]),
            kind=cast(JobKind, str(row["kind"])),
            state=cast(JobState, str(row["state"])),
            payload=cast(dict[str, Any], loads(str(row["payload_json"]))),
            request_hash=str(row["request_hash"]),
            idempotency_expires_at=(
                None
                if row["idempotency_expires_at"] is None
                else str(row["idempotency_expires_at"])
            ),
            progress=JobProgress.model_validate(loads(str(row["progress_json"]))),
            phase=phase,
            failure_stage=failure_stage,
            error_category=error_category,
            result=(
                None
                if row["result_json"] is None
                else cast(dict[str, Any], loads(str(row["result_json"])))
            ),
            error_code=None if row["error_code"] is None else str(row["error_code"]),
            attempt=int(row["attempt"]),
            fencing_token=int(row["fencing_token"]),
            lease_owner=None if row["lease_owner"] is None else str(row["lease_owner"]),
            lease_expires_at=(
                None if row["lease_expires_at"] is None else str(row["lease_expires_at"])
            ),
            heartbeat_at=None if row["heartbeat_at"] is None else str(row["heartbeat_at"]),
            cancel_requested_at=(
                None if row["cancel_requested_at"] is None else str(row["cancel_requested_at"])
            ),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            started_at=None if row["started_at"] is None else str(row["started_at"]),
            finished_at=None if row["finished_at"] is None else str(row["finished_at"]),
            last_event_id=last_event,
        )
