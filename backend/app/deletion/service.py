from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
from datetime import datetime, timedelta
from typing import Any

from app.audit.service import AuditService
from app.core.actors import Actor
from app.core.canonical_json import sha256
from app.core.clock import Clock, SystemClock, utc_timestamp
from app.core.errors import DomainError
from app.core.ids import new_ulid
from app.core.sqlite_errors import raise_sqlite_error
from app.deletion.gc import (
    DeletionUnsupportedError,
    canonical_path_key,
    orphan_artifact_files,
    referenced_paths,
    safe_artifact_path,
    unlink_artifact_file,
)
from app.deletion.models import (
    DatasetVersionDeletionImpact,
    DatasetVersionDeletionPreviewOut,
    DeletionEventBatch,
    DeletionOperationOut,
)
from app.deletion.repository import DeletionRepository
from app.jobs.repository import JobRepository
from app.storage.locks import ProjectWriterLock
from app.storage.sqlite import Database, deletion_authorization
from app.storage.workspace import Workspace

_LOGGER = logging.getLogger("xagenticdb.deletion")
_PREVIEW_TTL = timedelta(minutes=15)
_ORPHAN_GC_REVIEW_GRACE = timedelta(days=7)


class DeletionService:
    """Project-scoped, durable deletion workflow for Dataset Versions only."""

    def __init__(
        self,
        database: Database,
        workspace: Workspace,
        audit: AuditService,
        *,
        clock: Clock | None = None,
        repository: DeletionRepository | None = None,
        job_repository: JobRepository | None = None,
    ) -> None:
        self.database = database
        self.workspace = workspace
        self.audit = audit
        self.clock = clock or SystemClock()
        self.repository = repository or DeletionRepository()
        self.jobs = job_repository or JobRepository()
        self._next_orphan_sweep_at = 0.0

    def preview_dataset_version(
        self, project_id: str, dataset_id: str, version_id: str
    ) -> DatasetVersionDeletionPreviewOut:
        now_value = self.clock.now()
        now = utc_timestamp(now_value)
        preview_id = new_ulid()
        expires_at = utc_timestamp(now_value + _PREVIEW_TTL)
        try:
            with self.database.unit_of_work() as connection:
                closure = self._impact_closure(connection, project_id, dataset_id, version_id)
                if closure is None:
                    raise self._version_not_found()
                self.repository.insert_preview(
                    connection,
                    preview_id=preview_id,
                    project_id=project_id,
                    dataset_id=dataset_id,
                    version_id=version_id,
                    job_id=str(closure["job_id"]),
                    impact_digest=str(closure["impact_digest"]),
                    impact=closure["impact"],
                    expires_at=expires_at,
                    created_at=now,
                )
                self.repository.append_event(
                    connection,
                    operation_id=preview_id,
                    event_type="deletion.previewed",
                    state="previewed",
                    stage="review",
                    counts=self._counts(closure["impact"]),
                    created_at=now,
                )
                return DatasetVersionDeletionPreviewOut(
                    preview_id=preview_id,
                    project_id=project_id,
                    dataset_id=dataset_id,
                    dataset_name=str(closure["dataset_name"]),
                    version_id=version_id,
                    version_number=int(closure["version_number"]),
                    impact_digest=str(closure["impact_digest"]),
                    expires_at=expires_at,
                    impact=closure["impact"],
                )
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def confirm_dataset_version(
        self,
        project_id: str,
        *,
        preview_id: str,
        impact_digest: str,
        explicit_confirmation: bool,
    ) -> DeletionOperationOut:
        if explicit_confirmation is not True:
            raise DomainError(
                "DELETION_CONFIRMATION_REQUIRED",
                "Explicit permanent-deletion confirmation is required.",
                status_code=422,
            )
        now = utc_timestamp(self.clock.now())
        expired = False
        try:
            with self.database.unit_of_work() as connection:
                operation = self.repository.operation(connection, project_id, preview_id)
                if operation is None or str(operation["target_type"]) != "dataset_version":
                    raise self._operation_not_found()
                state = str(operation["state"])
                if state != "previewed":
                    if str(operation["impact_digest"]) != impact_digest:
                        raise self._stale_preview()
                    return self.repository.operation_output(connection, operation)
                if str(operation["impact_digest"]) != impact_digest:
                    raise self._stale_preview()
                if str(operation["expires_at"]) <= now:
                    connection.execute(
                        "UPDATE deletion_operations SET state = 'expired' WHERE id = ?",
                        (preview_id,),
                    )
                    self.repository.append_event(
                        connection,
                        operation_id=preview_id,
                        event_type="deletion.expired",
                        state="expired",
                        stage="expired",
                        counts={},
                        created_at=now,
                    )
                    expired = True
                else:
                    closure = self._impact_closure(
                        connection,
                        project_id,
                        str(operation["dataset_id"]),
                        str(operation["target_id"]),
                    )
                    if closure is None or str(closure["impact_digest"]) != impact_digest:
                        raise self._stale_preview()
                    connection.execute(
                        "UPDATE deletion_operations SET state = 'protecting', confirmed_at = ? "
                        "WHERE id = ? AND state = 'previewed'",
                        (now, preview_id),
                    )
                    connection.execute(
                        """INSERT INTO deletion_scope_barriers(
                               operation_id, project_id, target_type, target_id,
                               dataset_id, target_job_id, active, created_at
                           ) VALUES (?, ?, 'dataset_version', ?, ?, ?, 1, ?)""",
                        (
                            preview_id,
                            project_id,
                            operation["target_id"],
                            operation["dataset_id"],
                            operation["target_job_id"],
                            now,
                        ),
                    )
                    self._request_target_job_cancellation(
                        connection, project_id, str(operation["target_job_id"]), now
                    )
                    self.repository.append_event(
                        connection,
                        operation_id=preview_id,
                        event_type="deletion.protecting",
                        state="protecting",
                        stage="draining_writer",
                        counts=self._counts(closure["impact"]),
                        created_at=now,
                    )
                    result_row = self.repository.operation(connection, project_id, preview_id)
                    if result_row is None:
                        raise RuntimeError("Protected deletion operation disappeared.")
                    result = self.repository.operation_output(connection, result_row)
        except sqlite3.Error as error:
            raise_sqlite_error(error)
        if expired:
            raise DomainError(
                "DELETION_PREVIEW_EXPIRED",
                "The deletion preview expired. Create a new preview.",
                status_code=409,
            )
        return result

    def get_operation(self, project_id: str, operation_id: str) -> DeletionOperationOut:
        try:
            with self.database.unit_of_work(write=False) as connection:
                row = self.repository.operation(connection, project_id, operation_id)
                if row is None or str(row["target_type"]) != "dataset_version":
                    raise self._operation_not_found()
                return self.repository.operation_output(connection, row)
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def get_dataset_version_operation(
        self, project_id: str, dataset_id: str, version_id: str
    ) -> DeletionOperationOut:
        try:
            with self.database.unit_of_work(write=False) as connection:
                row = self.repository.operation_for_version(
                    connection, project_id, dataset_id, version_id
                )
                if row is None:
                    raise self._operation_not_found()
                return self.repository.operation_output(connection, row)
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def events(
        self, project_id: str, operation_id: str, last_event_id: int = 0
    ) -> DeletionEventBatch:
        if last_event_id < 0:
            raise DomainError("VALIDATION_ERROR", "The event cursor is invalid.", status_code=422)
        try:
            with self.database.unit_of_work(write=False) as connection:
                row = self.repository.operation(connection, project_id, operation_id)
                if row is None or str(row["target_type"]) != "dataset_version":
                    raise self._operation_not_found()
                snapshot = self.repository.operation_output(connection, row)
                events = self.repository.events_after(connection, operation_id, last_event_id)
                return DeletionEventBatch(snapshot=snapshot, events=events)
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def retry_cleanup(self, project_id: str, operation_id: str) -> DeletionOperationOut:
        now = utc_timestamp(self.clock.now())
        try:
            with self.database.unit_of_work() as connection:
                row = self.repository.operation(connection, project_id, operation_id)
                if row is None or str(row["target_type"]) != "dataset_version":
                    raise self._operation_not_found()
                if str(row["state"]) != "cleanup_failed":
                    raise DomainError(
                        "DELETION_NOT_RETRYABLE",
                        "This deletion operation has no failed cleanup to retry.",
                        status_code=409,
                    )
                connection.execute(
                    "UPDATE deletion_operations SET state = 'cleanup_pending', "
                    "failure_code = NULL, retry_count = retry_count + 1 WHERE id = ?",
                    (operation_id,),
                )
                connection.execute(
                    "UPDATE deletion_file_tasks SET state = 'pending', failure_code = NULL, "
                    "retry_count = retry_count + 1, updated_at = ? "
                    "WHERE operation_id = ? AND state = 'failed'",
                    (now, operation_id),
                )
                self.repository.append_event(
                    connection,
                    operation_id=operation_id,
                    event_type="deletion.cleanup_progress",
                    state="cleanup_pending",
                    stage="retry_queued",
                    counts=self._task_counts(connection, operation_id),
                    created_at=now,
                )
                operation = self.repository.operation(connection, project_id, operation_id)
                if operation is None:
                    raise RuntimeError("Deletion operation disappeared during cleanup retry.")
                return self.repository.operation_output(connection, operation)
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def process_pending(self) -> None:
        try:
            with self.database.unit_of_work(write=False) as connection:
                operation_ids = self.repository.pending_operations(connection)
                work = tuple(
                    (operation_id, str(row[0]))
                    for operation_id in operation_ids
                    if (
                        row := connection.execute(
                            "SELECT project_id FROM deletion_operations WHERE id = ?",
                            (operation_id,),
                        ).fetchone()
                    )
                    is not None
                )
        except sqlite3.Error as error:
            raise_sqlite_error(error)
        for operation_id, project_id in work:
            lock = ProjectWriterLock(self.workspace.project_writer_lock_path(project_id))
            if not lock.try_acquire():
                continue
            try:
                state = self._operation_state(operation_id)
                if state == "protecting":
                    self._remove_records(operation_id, project_id)
                state = self._operation_state(operation_id)
                if state in {"cleanup_pending", "cleanup_failed"}:
                    target_type = self._operation_target_type(operation_id)
                    if target_type == "artifact_gc":
                        self._age_orphan_gc_review_tasks(operation_id, project_id)
                    else:
                        self._process_file_tasks(operation_id, project_id)
            finally:
                lock.release()
        self._sweep_orphan_artifacts()

    def _sweep_orphan_artifacts(self) -> None:
        if self._recovery_hold_active():
            return
        now_monotonic = time.monotonic()
        if now_monotonic < self._next_orphan_sweep_at:
            return
        self._next_orphan_sweep_at = now_monotonic + 300.0
        try:
            with self.database.unit_of_work(write=False) as connection:
                project_ids = tuple(
                    str(row[0])
                    for row in connection.execute("SELECT id FROM projects ORDER BY id").fetchall()
                )
        except sqlite3.Error:
            _LOGGER.warning("Artifact orphan sweep deferred; error_category=storage")
            return

        for project_id in project_ids:
            lock = ProjectWriterLock(self.workspace.project_writer_lock_path(project_id))
            if not lock.try_acquire():
                continue
            try:
                if self._recovery_hold_active():
                    continue
                operation_id: str | None = None
                now = utc_timestamp(self.clock.now())
                try:
                    with self.database.unit_of_work() as connection:
                        active_job = connection.execute(
                            """SELECT 1 FROM jobs WHERE project_id = ?
                               AND state IN ('queued', 'running', 'cancel_requested') LIMIT 1""",
                            (project_id,),
                        ).fetchone()
                        active_deletion = connection.execute(
                            """SELECT 1 FROM deletion_operations WHERE project_id = ?
                               AND target_type = 'dataset_version'
                               AND state IN ('protecting', 'cleanup_pending', 'cleanup_failed')
                               LIMIT 1""",
                            (project_id,),
                        ).fetchone()
                        if active_job is not None or active_deletion is not None:
                            continue
                        orphans = orphan_artifact_files(connection, self.workspace, project_id)
                        active_keys = {
                            str(row[0])
                            for row in connection.execute(
                                """SELECT canonical_path_key FROM deletion_file_tasks
                                   WHERE state IN (
                                       'pending', 'unlinking', 'failed', 'done', 'shared'
                                   )"""
                            ).fetchall()
                        }
                        candidates = tuple(
                            row
                            for row in orphans
                            if str(row["canonical_path_key"]) not in active_keys
                        )
                        if not candidates:
                            continue
                        operation_id = new_ulid()
                        orphan_bytes = sum(int(row["size_bytes"]) for row in candidates)
                        digest = sha256(
                            [[row["canonical_path_key"], row["size_bytes"]] for row in candidates]
                        )
                        connection.execute(
                            """INSERT INTO deletion_operations(
                                   id, project_id, target_type, target_id, dataset_id,
                                   target_job_id, state, impact_digest, impact_json,
                                   expires_at, created_at
                               ) VALUES (?, ?, 'artifact_gc', ?, NULL, NULL,
                                         'cleanup_pending', ?, ?, ?, ?)""",
                            (
                                operation_id,
                                project_id,
                                project_id,
                                digest,
                                json.dumps(
                                    {"orphan_files": len(candidates), "orphan_bytes": orphan_bytes},
                                    sort_keys=True,
                                    separators=(",", ":"),
                                ),
                                now,
                                now,
                            ),
                        )
                        self._queue_file_tasks(
                            connection,
                            operation_id,
                            project_id,
                            {"file_rows": (), "orphan_rows": candidates},
                            now,
                        )
                        self.repository.append_event(
                            connection,
                            operation_id=operation_id,
                            event_type="deletion.cleanup_progress",
                            state="cleanup_pending",
                            stage="orphan_sweep_queued",
                            counts={
                                "orphan_files": len(candidates),
                                "orphan_bytes": orphan_bytes,
                            },
                            created_at=now,
                        )
                except (OSError, ValueError, sqlite3.Error):
                    _LOGGER.warning("Artifact orphan sweep deferred; error_category=storage")
                    continue
                if operation_id is not None:
                    _LOGGER.info(
                        "Unreferenced artifacts recorded for review; operation_id=%s "
                        "candidate_count=%s minimum_age_days=%s",
                        operation_id,
                        len(candidates),
                        _ORPHAN_GC_REVIEW_GRACE.days,
                    )
            finally:
                lock.release()

    def _impact_closure(
        self,
        connection: sqlite3.Connection,
        project_id: str,
        dataset_id: str,
        version_id: str,
    ) -> dict[str, Any] | None:
        closure = self.repository.impact_closure(
            connection,
            project_id=project_id,
            dataset_id=dataset_id,
            version_id=version_id,
        )
        if closure is None:
            return None
        return closure

    def _remove_records(self, operation_id: str, project_id: str) -> None:
        now = utc_timestamp(self.clock.now())
        try:
            with self.database.unit_of_work() as connection:
                operation = self.repository.operation(connection, project_id, operation_id)
                if operation is None or str(operation["state"]) != "protecting":
                    return
                dataset_id = str(operation["dataset_id"])
                version_id = str(operation["target_id"])
                closure = self._impact_closure(connection, project_id, dataset_id, version_id)
                if closure is None:
                    raise RuntimeError("Protected Dataset Version disappeared before cleanup.")
                # The lock proves no current implementation writer is in its write path. Fence
                # any queued/cancel-requested stale attempt before deleting its Job row.
                self._finish_target_job_cancellation(
                    connection, project_id, str(operation["target_job_id"]), now
                )
                closure = self._impact_closure(connection, project_id, dataset_id, version_id)
                if closure is None:
                    raise RuntimeError("Protected Dataset Version disappeared during cleanup.")
                connection.execute(
                    "UPDATE deletion_operations SET impact_json = ? WHERE id = ?",
                    (
                        json.dumps(
                            closure["impact"].model_dump(mode="json"),
                            sort_keys=True,
                            separators=(",", ":"),
                        ),
                        operation_id,
                    ),
                )
                self._queue_file_tasks(connection, operation_id, project_id, closure, now)
                authorization_rows = self._authorization_rows(closure)
                with deletion_authorization(connection, operation_id):
                    connection.executemany(
                        """INSERT INTO deletion_authorization_closure(
                               operation_id, project_id, target_type, target_id,
                               dataset_id, entity_type, entity_id
                           ) VALUES (?, ?, 'dataset_version', ?, ?, ?, ?)""",
                        tuple(
                            (
                                operation_id,
                                project_id,
                                version_id,
                                dataset_id,
                                entity_type,
                                entity_id,
                            )
                            for entity_type, entity_id in authorization_rows
                        ),
                    )
                    connection.executemany(
                        """INSERT INTO deletion_authorized_entities(
                               operation_id, project_id, entity_type, entity_id
                           ) VALUES (?, ?, ?, ?)""",
                        tuple(
                            (operation_id, project_id, entity_type, entity_id)
                            for entity_type, entity_id in authorization_rows
                        ),
                    )
                    connection.execute(
                        "DELETE FROM dataset_profiles "
                        "WHERE project_id = ? AND dataset_version_id = ?",
                        (project_id, version_id),
                    )
                    connection.execute(
                        "DELETE FROM dataset_intelligence_contexts "
                        "WHERE project_id = ? AND dataset_version_id = ?",
                        (project_id, version_id),
                    )
                    connection.execute(
                        "DELETE FROM dataset_versions "
                        "WHERE project_id = ? AND dataset_id = ? AND id = ?",
                        (project_id, dataset_id, version_id),
                    )
                    for artifact_id in closure["delete_artifact_ids"]:
                        connection.execute(
                            "DELETE FROM artifacts WHERE project_id = ? AND id = ?",
                            (project_id, artifact_id),
                        )
                    if closure["delete_job"]:
                        for event_id in closure["event_ids"]:
                            connection.execute(
                                "DELETE FROM job_events WHERE event_id = ? AND job_id = ?",
                                (event_id, closure["job_id"]),
                            )
                        connection.execute(
                            "DELETE FROM jobs WHERE project_id = ? AND id = ?",
                            (project_id, closure["job_id"]),
                        )
                    connection.execute(
                        "DELETE FROM deletion_authorized_entities WHERE operation_id = ?",
                        (operation_id,),
                    )
                self.audit.append(
                    connection,
                    Actor(kind="system", ref="deletion-service"),
                    "dataset_version.deleted",
                    "dataset_version",
                    version_id,
                    project_id=project_id,
                    details={
                        "deletion_operation_id": operation_id,
                        "counts": self._audit_counts(closure["impact"]),
                    },
                )
                connection.execute(
                    "UPDATE deletion_scope_barriers SET active = 0 WHERE operation_id = ?",
                    (operation_id,),
                )
                task_counts = self._task_counts(connection, operation_id)
                next_state = "cleanup_pending" if task_counts["pending"] else "completed"
                connection.execute(
                    "UPDATE deletion_operations SET state = ?, completed_at = ? WHERE id = ?",
                    (next_state, now if next_state == "completed" else None, operation_id),
                )
                self.repository.append_event(
                    connection,
                    operation_id=operation_id,
                    event_type=(
                        "deletion.records_removed"
                        if next_state == "cleanup_pending"
                        else "deletion.completed"
                    ),
                    state=next_state,
                    stage=("records_removed" if next_state == "cleanup_pending" else "complete"),
                    counts=task_counts,
                    created_at=now,
                )
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def _process_file_tasks(self, operation_id: str, project_id: str) -> None:
        with self.database.unit_of_work(write=False) as connection:
            tasks = connection.execute(
                """SELECT id, stored_rel_path, canonical_path_key, state
                   FROM deletion_file_tasks WHERE operation_id = ?
                     AND task_kind = 'owned_artifact'
                     AND state IN ('pending', 'unlinking', 'failed') ORDER BY id""",
                (operation_id,),
            ).fetchall()
        for task in tasks:
            task_id = str(task["id"])
            relative_path = str(task["stored_rel_path"])
            now = utc_timestamp(self.clock.now())
            try:
                with self.database.unit_of_work() as connection:
                    references = referenced_paths(connection)
                    if canonical_path_key(relative_path) in references:
                        connection.execute(
                            "UPDATE deletion_file_tasks SET state = 'shared', failure_code = NULL, "
                            "updated_at = ? WHERE id = ? "
                            "AND state IN ('pending', 'failed', 'unlinking')",
                            (now, task_id),
                        )
                        self._append_cleanup_event(connection, operation_id, now)
                        continue
                    connection.execute(
                        "UPDATE deletion_file_tasks SET state = 'unlinking', failure_code = NULL, "
                        "updated_at = ? WHERE id = ? "
                        "AND state IN ('pending', 'failed', 'unlinking')",
                        (now, task_id),
                    )
                safe_artifact_path(self.workspace, project_id, relative_path)
                unlink_artifact_file(self.workspace, project_id, relative_path)
            except DeletionUnsupportedError:
                self._mark_task_failed(operation_id, task_id, "FILESYSTEM_DELETE_UNSUPPORTED")
                continue
            except ValueError:
                self._mark_task_failed(operation_id, task_id, "PATH_REJECTED")
                continue
            except OSError as error:
                self._mark_task_failed(
                    operation_id,
                    task_id,
                    "FILE_BUSY" if self._is_sharing_error(error) else "FILE_CLEANUP_FAILED",
                )
                continue
            with self.database.unit_of_work() as connection:
                connection.execute(
                    "UPDATE deletion_file_tasks SET state = 'done', failure_code = NULL, "
                    "updated_at = ? WHERE id = ? AND state = 'unlinking'",
                    (utc_timestamp(self.clock.now()), task_id),
                )
                self._append_cleanup_event(
                    connection, operation_id, utc_timestamp(self.clock.now())
                )
        self._finish_cleanup_state(operation_id)

    def _age_orphan_gc_review_tasks(self, operation_id: str, project_id: str) -> None:
        if self._recovery_hold_active():
            return
        now = utc_timestamp(self.clock.now())
        now_dt = self.clock.now()
        changed = False
        review_count = 0
        try:
            with self.database.unit_of_work() as connection:
                references = referenced_paths(connection)
                tasks = connection.execute(
                    """SELECT id, stored_rel_path, state, failure_code, created_at
                       FROM deletion_file_tasks WHERE operation_id = ?
                         AND task_kind = 'orphan_artifact'
                         AND state IN ('pending', 'unlinking', 'failed') ORDER BY id""",
                    (operation_id,),
                ).fetchall()
                for task in tasks:
                    task_id = str(task["id"])
                    path = str(task["stored_rel_path"])
                    if canonical_path_key(path) in references:
                        connection.execute(
                            "UPDATE deletion_file_tasks SET state = 'shared', failure_code = NULL, "
                            "updated_at = ? WHERE id = ? "
                            "AND state IN ('pending', 'unlinking', 'failed')",
                            (now, task_id),
                        )
                        changed = True
                        continue
                    if str(task["failure_code"] or "") == "ORPHAN_REVIEW_REQUIRED":
                        review_count += 1
                        continue
                    try:
                        created_at = str(task["created_at"])
                        created_dt = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
                    except (TypeError, ValueError):
                        # Bad timestamps cannot authorize any destructive action or aging.
                        continue
                    if now_dt - created_dt < _ORPHAN_GC_REVIEW_GRACE:
                        continue
                    connection.execute(
                        "UPDATE deletion_file_tasks SET state = 'failed', "
                        "failure_code = 'ORPHAN_REVIEW_REQUIRED', updated_at = ? "
                        "WHERE id = ? AND state IN ('pending', 'unlinking', 'failed')",
                        (now, task_id),
                    )
                    review_count += 1
                    changed = True
                if changed:
                    counts = self._task_counts(connection, operation_id)
                    failed_count = int(
                        connection.execute(
                            "SELECT COUNT(*) FROM deletion_file_tasks WHERE operation_id = ? "
                            "AND state = 'failed'",
                            (operation_id,),
                        ).fetchone()[0]
                    )
                    state = (
                        "cleanup_failed"
                        if failed_count
                        else ("cleanup_pending" if counts["pending"] else "completed")
                    )
                    failure_code = "ORPHAN_REVIEW_REQUIRED" if failed_count else None
                    connection.execute(
                        "UPDATE deletion_operations SET state = ?, failure_code = ?, "
                        "completed_at = CASE WHEN ? = 'completed' THEN ? ELSE NULL END "
                        "WHERE id = ?",
                        (state, failure_code, state, now, operation_id),
                    )
                    self.repository.append_event(
                        connection,
                        operation_id=operation_id,
                        event_type=(
                            "deletion.cleanup_failed"
                            if state == "cleanup_failed"
                            else "deletion.completed"
                            if state == "completed"
                            else "deletion.cleanup_progress"
                        ),
                        state=state,
                        stage=(
                            "orphan_review_required"
                            if state == "cleanup_failed"
                            else "complete"
                            if state == "completed"
                            else "aging_orphan_candidates"
                        ),
                        counts={
                            "orphan_files": counts["pending"]
                            + counts["cleaned"]
                            + counts["preserved"],
                            "review_required": failed_count,
                        },
                        created_at=now,
                    )
        except sqlite3.Error as error:
            raise_sqlite_error(error)
        if review_count and changed:
            _LOGGER.warning(
                "Unreferenced artifact files require explicit review; operation_id=%s "
                "candidate_count=%s",
                operation_id,
                review_count,
            )

    def _recovery_hold_active(self) -> bool:
        try:
            self.workspace.recovery_hold_path.lstat()
            return True
        except FileNotFoundError:
            return False
        except OSError:
            # An unreadable/ambiguous hold marker is treated as an active recovery.
            return True

    def _operation_target_type(self, operation_id: str) -> str:
        with self.database.unit_of_work(write=False) as connection:
            row = connection.execute(
                "SELECT target_type FROM deletion_operations WHERE id = ?", (operation_id,)
            ).fetchone()
            return "missing" if row is None else str(row[0])

    def _finish_cleanup_state(self, operation_id: str) -> None:
        now = utc_timestamp(self.clock.now())
        with self.database.unit_of_work() as connection:
            counts = self._task_counts(connection, operation_id)
            failed = int(
                connection.execute(
                    "SELECT COUNT(*) FROM deletion_file_tasks "
                    "WHERE operation_id = ? AND state = 'failed'",
                    (operation_id,),
                ).fetchone()[0]
            )
            state = (
                "cleanup_failed"
                if failed
                else "cleanup_pending"
                if counts["pending"]
                else "completed"
            )
            failure_code = None
            if failed:
                review_required = connection.execute(
                    "SELECT 1 FROM deletion_file_tasks WHERE operation_id = ? "
                    "AND state = 'failed' AND failure_code = 'ORPHAN_REVIEW_REQUIRED' LIMIT 1",
                    (operation_id,),
                ).fetchone()
                failure_code = (
                    "ORPHAN_REVIEW_REQUIRED"
                    if review_required is not None
                    else "FILE_CLEANUP_RETRYABLE"
                )
            connection.execute(
                "UPDATE deletion_operations SET state = ?, failure_code = ?, "
                "completed_at = CASE WHEN ? = 'completed' THEN ? ELSE NULL END WHERE id = ?",
                (state, failure_code, state, now, operation_id),
            )
            self.repository.append_event(
                connection,
                operation_id=operation_id,
                event_type="deletion.cleanup_failed" if failed else "deletion.completed",
                state=state,
                stage="cleaning_files" if failed or counts["pending"] else "complete",
                counts=counts,
                created_at=now,
            )

    def _mark_task_failed(self, operation_id: str, task_id: str, code: str) -> None:
        now = utc_timestamp(self.clock.now())
        with self.database.unit_of_work() as connection:
            connection.execute(
                "UPDATE deletion_file_tasks SET state = 'failed', failure_code = ?, "
                "retry_count = retry_count + 1, updated_at = ? "
                "WHERE id = ? AND state IN ('pending', 'unlinking', 'failed')",
                (code, now, task_id),
            )
            self._append_cleanup_event(connection, operation_id, now)

    def _append_cleanup_event(
        self, connection: sqlite3.Connection, operation_id: str, now: str
    ) -> None:
        counts = self._task_counts(connection, operation_id)
        self.repository.append_event(
            connection,
            operation_id=operation_id,
            event_type="deletion.cleanup_progress",
            state="cleanup_pending",
            stage="cleaning_files",
            counts=counts,
            created_at=now,
        )

    def _queue_file_tasks(
        self,
        connection: sqlite3.Connection,
        operation_id: str,
        project_id: str,
        closure: dict[str, Any],
        now: str,
    ) -> None:
        rows = [
            {
                **row,
                "task_kind": "owned_artifact",
                "artifact_id": str(row["id"]),
                "job_id": str(row["job_id"]),
            }
            for row in closure["file_rows"]
        ]
        rows.extend(
            {
                **row,
                "task_kind": "orphan_artifact",
                "artifact_id": None,
                "job_id": None,
            }
            for row in closure.get("orphan_rows", ())
        )
        for row in rows:
            connection.execute(
                """INSERT INTO deletion_file_tasks(
                       id, operation_id, project_id, task_kind, artifact_id, job_id,
                       stored_rel_path, canonical_path_key, state, created_at, updated_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                   ON CONFLICT DO NOTHING""",
                (
                    new_ulid(),
                    operation_id,
                    project_id,
                    row["task_kind"],
                    row["artifact_id"],
                    row["job_id"],
                    row["stored_rel_path"],
                    row.get("canonical_path_key")
                    or canonical_path_key(str(row["stored_rel_path"])),
                    now,
                    now,
                ),
            )

    def _authorization_rows(self, closure: dict[str, Any]) -> tuple[tuple[str, str], ...]:
        result: list[tuple[str, str]] = [("dataset_version", str(closure["version_id"]))]
        result.extend(("dataset_profile", value) for value in closure["profile_ids"])
        result.extend(("dataset_intelligence_context", value) for value in closure["context_ids"])
        result.extend(("artifact", value) for value in closure["delete_artifact_ids"])
        if closure["delete_job"]:
            result.append(("job", str(closure["job_id"])))
            result.extend(("job_event", str(value)) for value in closure["event_ids"])
        return tuple(result)

    def _request_target_job_cancellation(
        self, connection: sqlite3.Connection, project_id: str, job_id: str, now: str
    ) -> None:
        row = connection.execute(
            "SELECT state FROM jobs WHERE project_id = ? AND id = ?", (project_id, job_id)
        ).fetchone()
        if row is None or str(row["state"]) in {
            "succeeded",
            "failed",
            "cancelled",
            "cancel_requested",
        }:
            return
        previous = str(row["state"])
        if previous == "queued":
            connection.execute(
                """UPDATE jobs SET state = 'cancelled', lease_owner = NULL, lease_expires_at = NULL,
                          finished_at = ?, updated_at = ? WHERE project_id = ? AND id = ?""",
                (now, now, project_id, job_id),
            )
            self._append_job_event(connection, job_id, "job.cancelled", {"state": "cancelled"}, now)
        elif previous == "running":
            connection.execute(
                "UPDATE jobs SET state = 'cancel_requested', cancel_requested_at = ?, "
                "updated_at = ? WHERE project_id = ? AND id = ?",
                (now, now, project_id, job_id),
            )
            self._append_job_event(
                connection, job_id, "job.cancel_requested", {"state": "cancel_requested"}, now
            )

    def _finish_target_job_cancellation(
        self, connection: sqlite3.Connection, project_id: str, job_id: str, now: str
    ) -> None:
        row = connection.execute(
            "SELECT state, fencing_token FROM jobs WHERE project_id = ? AND id = ?",
            (project_id, job_id),
        ).fetchone()
        if row is None or str(row["state"]) not in {"running", "cancel_requested"}:
            return
        operation = connection.execute(
            """SELECT operation_id FROM deletion_scope_barriers
               WHERE project_id = ? AND target_job_id = ? AND active = 1""",
            (project_id, job_id),
        ).fetchone()
        if operation is None:
            raise RuntimeError("The protected Job has no active deletion barrier.")
        operation_id = str(operation["operation_id"])
        with deletion_authorization(connection, operation_id):
            connection.execute(
                """UPDATE jobs SET state = 'cancelled', fencing_token = fencing_token + 1,
                          lease_owner = NULL, lease_expires_at = NULL,
                          finished_at = ?, updated_at = ? WHERE project_id = ? AND id = ?""",
                (now, now, project_id, job_id),
            )
        self._append_job_event(connection, job_id, "job.cancelled", {"state": "cancelled"}, now)

    def _append_job_event(
        self,
        connection: sqlite3.Connection,
        job_id: str,
        event_type: str,
        payload: dict[str, Any],
        now: str,
    ) -> None:
        self.jobs.append_event(
            connection,
            job_id=job_id,
            event_type=event_type,
            payload=payload,
            created_at=now,
        )

    def _operation_state(self, operation_id: str) -> str:
        with self.database.unit_of_work(write=False) as connection:
            row = connection.execute(
                "SELECT state FROM deletion_operations WHERE id = ?", (operation_id,)
            ).fetchone()
            return "missing" if row is None else str(row["state"])

    @staticmethod
    def _task_counts(connection: sqlite3.Connection, operation_id: str) -> dict[str, int]:
        row = connection.execute(
            """SELECT
                   SUM(CASE WHEN state IN ('pending', 'unlinking', 'failed')
                            THEN 1 ELSE 0 END) AS pending,
                   SUM(CASE WHEN state = 'done' THEN 1 ELSE 0 END) AS cleaned,
                   SUM(CASE WHEN state = 'shared' THEN 1 ELSE 0 END) AS preserved
               FROM deletion_file_tasks WHERE operation_id = ?""",
            (operation_id,),
        ).fetchone()
        return {
            "pending": int(row["pending"] or 0),
            "cleaned": int(row["cleaned"] or 0),
            "preserved": int(row["preserved"] or 0),
        }

    @staticmethod
    def _counts(impact: DatasetVersionDeletionImpact) -> dict[str, int]:
        return {
            "jobs": impact.jobs,
            "job_events": impact.job_events,
            "profiles": impact.profiles,
            "contexts": impact.contexts,
            "artifacts": impact.artifacts,
            "owned_files": impact.owned_files,
            "shared_files_preserved": impact.shared_files_preserved,
        }

    @staticmethod
    def _audit_counts(impact: DatasetVersionDeletionImpact) -> dict[str, int]:
        return {
            "jobs": impact.jobs,
            "job_events": impact.job_events,
            "profiles": impact.profiles,
            "contexts": impact.contexts,
            "artifacts": impact.artifacts,
            "owned_files": impact.owned_files,
        }

    @staticmethod
    def _is_sharing_error(error: OSError) -> bool:
        return os.name == "nt" and getattr(error, "winerror", None) in {5, 32, 33}

    @staticmethod
    def _version_not_found() -> DomainError:
        return DomainError(
            "DATASET_VERSION_NOT_FOUND",
            "The requested Dataset Version was not found in this Project.",
            status_code=404,
        )

    @staticmethod
    def _operation_not_found() -> DomainError:
        return DomainError(
            "DELETION_OPERATION_NOT_FOUND",
            "The deletion operation was not found in this Project.",
            status_code=404,
        )

    @staticmethod
    def _stale_preview() -> DomainError:
        return DomainError(
            "DELETION_PREVIEW_STALE",
            "The deletion impact changed. Create a new preview.",
            status_code=409,
        )
