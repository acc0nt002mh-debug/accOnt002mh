from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timedelta
from typing import Any, get_args

from app.core.canonical_json import sha256
from app.core.clock import Clock, SystemClock, utc_timestamp
from app.core.errors import DomainError
from app.core.ids import new_ulid
from app.core.sqlite_errors import raise_sqlite_error
from app.idempotency.store import IDEMPOTENCY_TTL, validate_idempotency_key
from app.jobs.models import (
    JobCreateResult,
    JobErrorCategory,
    JobEventBatch,
    JobOut,
    JobPage,
    JobPhase,
    JobProgress,
    JobRecord,
)
from app.jobs.repository import JOB_ERROR_CODE_PATTERN, JobRepository
from app.storage.sqlite import Database

_LOGGER = logging.getLogger("xagenticdb.jobs")
_EVENT_FIELDS = frozenset(
    {
        "state",
        "stage",
        "completed",
        "total",
        "unit",
        "attempt",
        "error_code",
        "phase",
        "failure_stage",
        "error_category",
    }
)
_JOB_PHASES = frozenset(get_args(JobPhase))
_JOB_ERROR_CATEGORIES = frozenset(get_args(JobErrorCategory))


class JobService:
    def __init__(
        self,
        database: Database,
        *,
        clock: Clock | None = None,
        repository: JobRepository | None = None,
    ) -> None:
        self.database = database
        self.clock = clock or SystemClock()
        self.repository = repository or JobRepository()

    def create_conversion(
        self,
        *,
        project_id: str,
        dataset_id: str,
        source_id: str,
        idempotency_key: str,
        idempotency_path: str,
        options: dict[str, str],
    ) -> JobCreateResult:
        key = validate_idempotency_key(idempotency_key)
        payload = {"dataset_id": dataset_id, "source_id": source_id, "options": options}
        request_hash = sha256(payload)
        now_value = self.clock.now()
        now = utc_timestamp(now_value)
        expires = utc_timestamp(now_value + IDEMPOTENCY_TTL)
        try:
            with self.database.unit_of_work() as connection:
                target = connection.execute(
                    """SELECT 1 FROM datasets AS d
                       JOIN source_files AS s ON s.project_id = d.project_id
                       WHERE d.project_id = ? AND d.id = ? AND s.id = ?""",
                    (project_id, dataset_id, source_id),
                ).fetchone()
                if target is None:
                    raise DomainError(
                        "DATASET_SOURCE_NOT_FOUND",
                        "The Dataset and Source must both belong to this Project.",
                        status_code=404,
                    )
                existing = self.repository.find_idempotent(
                    connection, key=key, path=idempotency_path
                )
                if existing is not None:
                    if (
                        existing.idempotency_expires_at is not None
                        and existing.idempotency_expires_at <= now
                    ):
                        self.repository.release_idempotency_key(connection, existing.id)
                    elif existing.request_hash != request_hash:
                        raise DomainError(
                            "IDEMPOTENCY_KEY_REUSED",
                            "The Idempotency-Key was already used for a different request.",
                            status_code=422,
                        )
                    else:
                        # Replays return the original Job, including terminal state, during TTL.
                        return JobCreateResult(job=existing, replay=True)

                deletion_in_progress = connection.execute(
                    """SELECT 1
                       FROM deletion_scope_barriers AS b
                       JOIN dataset_versions AS v
                         ON v.project_id = b.project_id AND v.id = b.target_id
                       WHERE b.active = 1 AND b.project_id = ? AND b.dataset_id = ?
                         AND v.source_id = ?
                       LIMIT 1""",
                    (project_id, dataset_id, source_id),
                ).fetchone()
                if deletion_in_progress is not None:
                    raise DomainError(
                        "DELETION_IN_PROGRESS",
                        "Deletion is in progress for this Dataset and Source. Try again later.",
                        status_code=409,
                    )

                job_id = new_ulid()
                self.repository.create(
                    connection,
                    job_id=job_id,
                    project_id=project_id,
                    source_id=source_id,
                    kind="source_conversion",
                    idempotency_key=key,
                    idempotency_path=idempotency_path,
                    request_hash=request_hash,
                    idempotency_expires_at=expires,
                    payload=payload,
                    created_at=now,
                )
                self.repository.append_event(
                    connection,
                    job_id=job_id,
                    event_type="job.queued",
                    payload={"state": "queued", "stage": "queued"},
                    created_at=now,
                )
                job = self.repository.get_by_id(connection, job_id)
                if job is None:
                    raise RuntimeError("Created Job could not be read in its transaction.")
                return JobCreateResult(job=job, replay=False)
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def create_source_upload_in_transaction(
        self,
        connection: sqlite3.Connection,
        *,
        project_id: str,
        source_id: str,
        session_id: str,
        now: str,
    ) -> JobRecord:
        if not connection.in_transaction:
            raise RuntimeError("Job creation requires the caller's open transaction.")
        payload = {"source_id": source_id, "upload_session_id": session_id}
        request_hash = sha256(payload)
        job_id = new_ulid()
        self.repository.create(
            connection,
            job_id=job_id,
            project_id=project_id,
            source_id=source_id,
            kind="source_upload",
            idempotency_key=None,
            idempotency_path=None,
            request_hash=request_hash,
            idempotency_expires_at=None,
            payload=payload,
            created_at=now,
        )
        self.repository.append_event(
            connection,
            job_id=job_id,
            event_type="job.queued",
            payload={"state": "queued", "stage": "queued"},
            created_at=now,
        )
        job = self.repository.get_by_id(connection, job_id)
        if job is None:
            raise RuntimeError("Created source upload Job could not be read.")
        return job

    def get(self, project_id: str, job_id: str) -> JobRecord:
        try:
            with self.database.unit_of_work(write=False) as connection:
                job = self.repository.get(connection, project_id, job_id)
                if job is None:
                    raise self._not_found()
                return job
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def list_for_project(self, project_id: str, *, limit: int = 50) -> JobPage:
        bounded_limit = max(1, min(limit, 100))
        try:
            with self.database.unit_of_work(write=False) as connection:
                exists = connection.execute(
                    "SELECT 1 FROM projects WHERE id = ?", (project_id,)
                ).fetchone()
                if exists is None:
                    raise DomainError(
                        "PROJECT_NOT_FOUND", "The requested Project was not found.", status_code=404
                    )
                records = self.repository.list_for_project(connection, project_id, bounded_limit)
                return JobPage(
                    items=tuple(self.output(record) for record in records), limit=bounded_limit
                )
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    @staticmethod
    def output(job: JobRecord) -> JobOut:
        return JobService._out(job)

    def cancel(self, project_id: str, job_id: str) -> JobRecord:
        now = utc_timestamp(self.clock.now())
        try:
            with self.database.unit_of_work() as connection:
                before = self.repository.get(connection, project_id, job_id)
                if before is None:
                    raise self._not_found()
                after = self.repository.request_cancel(
                    connection, job_id=job_id, project_id=project_id, now=now
                )
                if after is None:
                    raise RuntimeError("Job disappeared during cancellation.")
                if after.state != before.state:
                    event_type = (
                        "job.cancelled" if after.state == "cancelled" else "job.cancel_requested"
                    )
                    payload: dict[str, str | int | bool | None] = {"state": after.state}
                    self._append(connection, after.id, event_type, payload, now)
                    after = self.repository.get(connection, project_id, job_id) or after
                return after
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def claim_next(self, worker_id: str, *, lease_seconds: int = 30) -> JobRecord | None:
        if lease_seconds < 1:
            raise ValueError("Job lease must be at least one second.")
        now_value = self.clock.now()
        now = utc_timestamp(now_value)
        lease_expires = utc_timestamp(now_value + timedelta(seconds=lease_seconds))
        try:
            with self.database.unit_of_work() as connection:
                row = self.repository.claimable(connection, now)
                if row is None:
                    return None
                job_id = str(row["id"])
                old_state = str(row["state"])
                attempt = int(row["attempt"]) + 1
                fencing_token = int(row["fencing_token"]) + 1
                self.repository.claim(
                    connection,
                    job_id=job_id,
                    worker_id=worker_id,
                    lease_expires_at=lease_expires,
                    heartbeat_at=now,
                    attempt=attempt,
                    fencing_token=fencing_token,
                    started_at=now,
                    updated_at=now,
                )
                event_type = "job.started" if old_state == "queued" else "job.recovered"
                self._append(
                    connection,
                    job_id,
                    event_type,
                    {
                        "state": "running" if old_state == "queued" else old_state,
                        "attempt": attempt,
                    },
                    now,
                )
                return self.repository.get_by_id(connection, job_id)
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def heartbeat(
        self, job_id: str, worker_id: str, fencing_token: int, *, lease_seconds: int = 30
    ) -> bool:
        now_value = self.clock.now()
        now = utc_timestamp(now_value)
        expires = utc_timestamp(now_value + timedelta(seconds=lease_seconds))
        try:
            with self.database.unit_of_work() as connection:
                cursor = connection.execute(
                    """UPDATE jobs SET heartbeat_at = ?, lease_expires_at = ?, updated_at = ?
                       WHERE id = ? AND lease_owner = ? AND fencing_token = ?
                         AND state IN ('running', 'cancel_requested')""",
                    (now, expires, now, job_id, worker_id, fencing_token),
                )
                return cursor.rowcount == 1
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def is_cancel_requested(self, job_id: str, fencing_token: int) -> bool:
        try:
            with self.database.unit_of_work(write=False) as connection:
                row = connection.execute(
                    "SELECT state, fencing_token FROM jobs WHERE id = ?", (job_id,)
                ).fetchone()
                return (
                    row is None
                    or int(row["fencing_token"]) != fencing_token
                    or str(row["state"]) != "running"
                )
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def report_progress(
        self,
        job_id: str,
        worker_id: str,
        fencing_token: int,
        progress: JobProgress,
        *,
        lease_seconds: int = 30,
    ) -> bool:
        now_value = self.clock.now()
        now = utc_timestamp(now_value)
        expires = utc_timestamp(now_value + timedelta(seconds=lease_seconds))
        try:
            with self.database.unit_of_work() as connection:
                old = self.repository.get_by_id(connection, job_id)
                if (
                    old is None
                    or old.fencing_token != fencing_token
                    or old.lease_owner != worker_id
                ):
                    return False
                if old.state != "running":
                    return False
                pct_before = self._percent(old.progress)
                pct_after = self._percent(progress)
                if old.progress.stage != progress.stage:
                    should_emit = True
                elif pct_before is not None and pct_after is not None:
                    should_emit = pct_after != pct_before
                else:
                    last_update = datetime.fromisoformat(old.updated_at.replace("Z", "+00:00"))
                    should_emit = (now_value - last_update).total_seconds() >= 1
                values: dict[str, object] = {
                    "progress_json": progress.model_dump_json(),
                    "heartbeat_at": now,
                    "lease_expires_at": expires,
                    "updated_at": now,
                }
                if not self.repository.update_job(
                    connection,
                    job_id=job_id,
                    fencing_token=fencing_token,
                    values=values,
                ):
                    return False
                if should_emit:
                    payload: dict[str, str | int | bool | None] = {
                        "state": "running",
                        "stage": progress.stage,
                        "completed": progress.completed,
                        "total": progress.total,
                        "unit": progress.unit,
                    }
                    self._append(connection, job_id, "job.progress", payload, now)
                return True
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def report_phase(
        self,
        job_id: str,
        worker_id: str,
        fencing_token: int,
        phase: JobPhase,
        *,
        lease_seconds: int = 30,
    ) -> bool:
        if phase not in _JOB_PHASES:
            raise ValueError("Job phase is not in the diagnostic allowlist.")
        now_value = self.clock.now()
        now = utc_timestamp(now_value)
        expires = utc_timestamp(now_value + timedelta(seconds=lease_seconds))
        try:
            with self.database.unit_of_work() as connection:
                current = self.repository.get_by_id(connection, job_id)
                if (
                    current is None
                    or current.state != "running"
                    or current.lease_owner != worker_id
                    or current.fencing_token != fencing_token
                ):
                    return False
                changed = self.repository.update_job(
                    connection,
                    job_id=job_id,
                    fencing_token=fencing_token,
                    values={
                        "heartbeat_at": now,
                        "lease_expires_at": expires,
                        "updated_at": now,
                    },
                )
                if changed and current.phase != phase:
                    self._append(
                        connection,
                        job_id,
                        "job.progress",
                        {"state": "running", "stage": current.progress.stage, "phase": phase},
                        now,
                    )
                return changed
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def complete(
        self,
        job_id: str,
        worker_id: str,
        fencing_token: int,
        result: dict[str, Any],
    ) -> bool:
        now = utc_timestamp(self.clock.now())
        safe_result = self._safe_result(result)
        try:
            with self.database.unit_of_work() as connection:
                current = self.repository.get_by_id(connection, job_id)
                if (
                    current is None
                    or current.state not in {"running", "cancel_requested"}
                    or current.lease_owner != worker_id
                    or current.fencing_token != fencing_token
                ):
                    return False
                changed = self.repository.update_job(
                    connection,
                    job_id=job_id,
                    fencing_token=fencing_token,
                    values={
                        "state": "succeeded",
                        "result_json": json.dumps(
                            safe_result, sort_keys=True, separators=(",", ":"), allow_nan=False
                        ),
                        "lease_owner": None,
                        "lease_expires_at": None,
                        "updated_at": now,
                        "finished_at": now,
                    },
                )
                if not changed:
                    return False
                self._append(connection, job_id, "job.succeeded", {"state": "succeeded"}, now)
                return True
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def fail(
        self,
        job_id: str,
        worker_id: str,
        fencing_token: int,
        error_code: str,
        *,
        failure_stage: JobPhase | None = None,
        error_category: JobErrorCategory | None = None,
    ) -> bool:
        if not JOB_ERROR_CODE_PATTERN.fullmatch(error_code):
            raise ValueError("Job failure codes must be sanitized identifiers.")
        if failure_stage is not None and failure_stage not in _JOB_PHASES:
            raise ValueError("Failure stage is not in the diagnostic allowlist.")
        if error_category is not None and error_category not in _JOB_ERROR_CATEGORIES:
            raise ValueError("Failure category is not in the diagnostic allowlist.")
        now = utc_timestamp(self.clock.now())
        try:
            with self.database.unit_of_work() as connection:
                current = self.repository.get_by_id(connection, job_id)
                if (
                    current is None
                    or current.state != "running"
                    or current.lease_owner != worker_id
                    or current.fencing_token != fencing_token
                ):
                    return False
                changed = self.repository.update_job(
                    connection,
                    job_id=job_id,
                    fencing_token=fencing_token,
                    values={
                        "state": "failed",
                        "error_code": error_code,
                        "lease_owner": None,
                        "lease_expires_at": None,
                        "updated_at": now,
                        "finished_at": now,
                    },
                )
                if changed:
                    payload: dict[str, str | int | bool | None] = {
                        "state": "failed",
                        "error_code": error_code,
                    }
                    if failure_stage is not None:
                        payload["failure_stage"] = failure_stage
                    if error_category is not None:
                        payload["error_category"] = error_category
                    self._append(
                        connection,
                        job_id,
                        "job.failed",
                        payload,
                        now,
                    )
                return changed
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def finish_cancelled(self, job_id: str, worker_id: str, fencing_token: int) -> bool:
        now = utc_timestamp(self.clock.now())
        try:
            with self.database.unit_of_work() as connection:
                current = self.repository.get_by_id(connection, job_id)
                if (
                    current is None
                    or current.state != "cancel_requested"
                    or current.lease_owner != worker_id
                    or current.fencing_token != fencing_token
                ):
                    return False
                changed = self.repository.update_job(
                    connection,
                    job_id=job_id,
                    fencing_token=fencing_token,
                    values={
                        "state": "cancelled",
                        "lease_owner": None,
                        "lease_expires_at": None,
                        "updated_at": now,
                        "finished_at": now,
                    },
                )
                if changed:
                    self._append(connection, job_id, "job.cancelled", {"state": "cancelled"}, now)
                return changed
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def events_since(self, project_id: str, job_id: str, last_event_id: int) -> JobEventBatch:
        try:
            with self.database.unit_of_work(write=False) as connection:
                job = self.repository.get(connection, project_id, job_id)
                if job is None:
                    raise self._not_found()
                first, latest = self.repository.event_bounds(connection, job_id)
                gap = last_event_id > latest or (first > 0 and last_event_id < first - 1)
                snapshot = self._out(job) if gap else None
                events = self.repository.events_after(
                    connection,
                    job_id=job_id,
                    after_event_id=latest if gap else last_event_id,
                )
                return JobEventBatch(snapshot=snapshot, events=events)
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    @staticmethod
    def _append(
        connection: sqlite3.Connection,
        job_id: str,
        event_type: str,
        payload: dict[str, str | int | bool | None],
        created_at: str,
    ) -> None:
        if not set(payload).issubset(_EVENT_FIELDS):
            raise ValueError("Job event contains a field outside the progress allowlist.")
        event_id = JobRepository().append_event(
            connection,
            job_id=job_id,
            event_type=event_type,
            payload=payload,
            created_at=created_at,
        )
        safe_fields = {
            key: value
            for key, value in payload.items()
            if key
            in {
                "state",
                "stage",
                "phase",
                "completed",
                "total",
                "unit",
                "attempt",
                "error_code",
                "failure_stage",
                "error_category",
            }
        }
        _LOGGER.info(
            "Job event appended; job_id=%s event_id=%s event_type=%s fields=%s",
            job_id,
            event_id,
            event_type,
            safe_fields,
        )

    @staticmethod
    def _percent(progress: JobProgress) -> int | None:
        if progress.total <= 0:
            return None
        return min(100, progress.completed * 100 // progress.total)

    @staticmethod
    def _safe_result(result: dict[str, Any]) -> dict[str, Any]:
        allowed = {
            "source_id",
            "size_bytes",
            "sha256",
            "dataset_id",
            "dataset_version_id",
            "artifact_id",
            "row_count",
            "schema_fingerprint",
        }
        if not set(result).issubset(allowed):
            raise ValueError("Job results may contain only approved identifiers and counts.")
        for key, value in result.items():
            if key.endswith("_id") and (not isinstance(value, str) or len(value) != 26):
                raise ValueError("Job result identifiers are invalid.")
            if key == "size_bytes" and (
                isinstance(value, bool) or not isinstance(value, int) or value < 0
            ):
                raise ValueError("Job result size is invalid.")
            if key == "sha256" and (
                not isinstance(value, str)
                or len(value) != 64
                or any(c not in "0123456789abcdef" for c in value)
            ):
                raise ValueError("Job result checksum is invalid.")
            if key == "row_count" and (
                isinstance(value, bool) or not isinstance(value, int) or value < 0
            ):
                raise ValueError("Job row count is invalid.")
            if key == "schema_fingerprint" and (
                not isinstance(value, str)
                or len(value) != 64
                or any(c not in "0123456789abcdef" for c in value)
            ):
                raise ValueError("Job schema fingerprint is invalid.")
        return result

    @staticmethod
    def _not_found() -> DomainError:
        return DomainError(
            "JOB_NOT_FOUND", "The requested Job was not found in this Project.", status_code=404
        )

    @staticmethod
    def _out(job: JobRecord) -> JobOut:
        return JobOut(
            id=job.id,
            project_id=job.project_id,
            source_id=job.source_id,
            dataset_id=(
                str(job.payload["dataset_id"])
                if job.kind == "source_conversion"
                and isinstance(job.payload.get("dataset_id"), str)
                else None
            ),
            kind=job.kind,
            state=job.state,
            progress=job.progress,
            phase=job.phase,
            failure_stage=job.failure_stage,
            error_category=job.error_category,
            result=job.result,
            error_code=job.error_code,
            attempt=job.attempt,
            created_at=job.created_at,
            updated_at=job.updated_at,
            started_at=job.started_at,
            finished_at=job.finished_at,
            last_event_id=job.last_event_id,
        )
