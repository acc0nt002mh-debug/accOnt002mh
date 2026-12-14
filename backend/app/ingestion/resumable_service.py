from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import shutil
import sqlite3
import stat
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from typing import Any

from app.config import Settings
from app.core.actors import Actor
from app.core.canonical_json import sha256
from app.core.clock import Clock, SystemClock, utc_timestamp
from app.core.errors import DomainError
from app.core.file_lock import FileLockTimeout, advisory_file_lock
from app.core.hashing import HashResult, StreamingHasher
from app.core.ids import new_ulid
from app.core.sqlite_errors import raise_sqlite_error
from app.idempotency.store import IDEMPOTENCY_TTL, validate_idempotency_key
from app.ingestion.resumable_models import (
    UploadSessionCreateIn,
    UploadSessionCreateResult,
    UploadSessionOut,
    UploadSessionState,
)
from app.ingestion.resumable_repository import UploadSessionRepository
from app.ingestion.service import SourceService
from app.ingestion.sniff_magic import UnsupportedSourceFormatError, detect_source_format
from app.ingestion.upload import set_read_only
from app.jobs.models import JobProgress, JobRecord
from app.jobs.service import JobService
from app.jobs.worker import JobCancelled, JobFailure, JobLeaseLost
from app.storage.commit import StagedCommit
from app.storage.sqlite import Database
from app.storage.workspace import Workspace

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_COPY_BYTES = 1024 * 1024
_LOGGER = logging.getLogger("xagenticdb.uploads")


class UploadSessionService:
    """Filesystem-backed resumable upload sessions with durable SQLite metadata."""

    def __init__(
        self,
        database: Database,
        workspace: Workspace,
        settings: Settings,
        sources: SourceService,
        jobs: JobService,
        *,
        clock: Clock | None = None,
        repository: UploadSessionRepository | None = None,
    ) -> None:
        self.database = database
        self.workspace = workspace
        self.settings = settings
        self.sources = sources
        self.jobs = jobs
        self.clock = clock or SystemClock()
        self.repository = repository or UploadSessionRepository()

    def create(
        self,
        project_id: str,
        command: UploadSessionCreateIn,
        *,
        idempotency_key: str,
        idempotency_path: str,
    ) -> UploadSessionCreateResult:
        key = validate_idempotency_key(idempotency_key)
        original_name = self._safe_original_name(command.original_name)
        expected_size = command.expected_size_bytes
        if expected_size > self.settings.max_source_file_bytes:
            raise DomainError(
                "PAYLOAD_TOO_LARGE",
                "The file exceeds the configured maximum source size.",
                status_code=413,
            )
        if command.expected_sha256 is not None and not _SHA256.fullmatch(command.expected_sha256):
            raise DomainError(
                "VALIDATION_ERROR", "The expected SHA-256 is invalid.", status_code=422
            )
        request_body = {
            "original_name": original_name,
            "expected_size_bytes": expected_size,
            "expected_sha256": command.expected_sha256,
        }
        request_hash = sha256(request_body)
        now_value = self.clock.now()
        now = utc_timestamp(now_value)
        key_expires = utc_timestamp(now_value + IDEMPOTENCY_TTL)
        session_expires = utc_timestamp(
            now_value + timedelta(hours=self.settings.upload_session_ttl_hours)
        )

        try:
            with self.database.unit_of_work() as connection:
                existing = self.repository.get_idempotent(
                    connection, key=key, path=idempotency_path
                )
                if existing is not None:
                    if str(existing["idempotency_expires_at"]) <= now:
                        self.repository.release_expired_idempotency(connection, str(existing["id"]))
                    elif str(existing["request_hash"]) != request_hash:
                        raise DomainError(
                            "IDEMPOTENCY_KEY_REUSED",
                            "The Idempotency-Key was already used for a different upload session.",
                            status_code=422,
                        )
                    else:
                        return UploadSessionCreateResult(
                            session=self.repository.output(connection, existing), replay=True
                        )

                self._check_capacity(connection, project_id, expected_size)
                session_id = new_ulid()
                source_id = new_ulid()
                chunk_size = self.settings.upload_chunk_bytes
                chunk_count = (expected_size + chunk_size - 1) // chunk_size
                self.sources.begin_resumable_intake_in_transaction(
                    connection,
                    project_id=project_id,
                    source_id=source_id,
                    original_name=original_name,
                    actor=Actor(),
                )
                self.repository.insert(
                    connection,
                    session_id=session_id,
                    project_id=project_id,
                    source_id=source_id,
                    original_name=original_name,
                    expected_size_bytes=expected_size,
                    expected_sha256=command.expected_sha256,
                    chunk_size_bytes=chunk_size,
                    chunk_count=chunk_count,
                    idempotency_key=key,
                    idempotency_path=idempotency_path,
                    request_hash=request_hash,
                    idempotency_expires_at=key_expires,
                    expires_at=session_expires,
                    created_at=now,
                )
                row = self.repository.get(connection, project_id, session_id)
                if row is None:
                    raise RuntimeError("Created upload session could not be read.")
                return UploadSessionCreateResult(
                    session=self.repository.output(connection, row), replay=False
                )
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def get(self, project_id: str, session_id: str) -> UploadSessionOut:
        try:
            with self.database.unit_of_work(write=False) as connection:
                row = self.repository.get(connection, project_id, session_id)
                if row is None:
                    raise self._not_found()
                return self.repository.output(connection, row)
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    async def store_chunk(
        self,
        project_id: str,
        session_id: str,
        chunk_index: int,
        body: AsyncIterator[bytes],
        *,
        chunk_sha256: str,
        content_length: int | None,
    ) -> UploadSessionOut:
        if not _SHA256.fullmatch(chunk_sha256):
            raise DomainError(
                "VALIDATION_ERROR", "X-Chunk-SHA256 must be a lowercase SHA-256.", status_code=422
            )
        session = self.get(project_id, session_id)
        if session.state != "active":
            raise DomainError(
                "UPLOAD_SESSION_NOT_ACTIVE",
                "The upload session is not accepting chunks.",
                status_code=409,
            )
        if chunk_index < 0 or chunk_index >= session.chunk_count:
            raise DomainError(
                "UPLOAD_CHUNK_INVALID",
                "The chunk index is outside the upload session.",
                status_code=422,
            )
        expected_bytes = min(
            session.chunk_size_bytes,
            session.expected_size_bytes - chunk_index * session.chunk_size_bytes,
        )
        if content_length is not None and content_length != expected_bytes:
            raise DomainError(
                "UPLOAD_CHUNK_INVALID",
                "The chunk length does not match its range.",
                status_code=422,
            )

        chunk_directory = self._chunk_directory(project_id, session_id)
        chunk_directory.mkdir(parents=True, exist_ok=True)
        temp_path = chunk_directory / f".{chunk_index:08d}.{new_ulid()}.part"
        hasher = StreamingHasher(max_bytes=expected_bytes)
        try:
            with temp_path.open("xb") as destination:
                async for block in body:
                    if not isinstance(block, bytes):
                        raise DomainError(
                            "UPLOAD_CHUNK_INVALID", "The chunk body is invalid.", status_code=400
                        )
                    if not block:
                        continue
                    try:
                        hasher.update(block)
                    except ValueError:
                        raise DomainError(
                            "PAYLOAD_TOO_LARGE",
                            "The chunk exceeds its allowed range.",
                            status_code=413,
                        ) from None
                    await asyncio.to_thread(destination.write, block)
                await asyncio.to_thread(destination.flush)
                await asyncio.to_thread(os.fsync, destination.fileno())
            result = hasher.result()
            if result.size_bytes != expected_bytes or result.sha256 != chunk_sha256:
                raise DomainError(
                    "UPLOAD_CHUNK_CHECKSUM_MISMATCH",
                    "The chunk size or SHA-256 did not match.",
                    status_code=422,
                )
            return self._publish_chunk_file(project_id, session_id, chunk_index, temp_path, result)
        except BaseException:
            self._remove_file(temp_path)
            raise

    def _publish_chunk_file(
        self,
        project_id: str,
        session_id: str,
        chunk_index: int,
        temp_path: Path,
        result: HashResult,
    ) -> UploadSessionOut:
        lock_path = self.workspace.root / "locks" / "upload-session" / f"{session_id}.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        final_path = self._chunk_path(project_id, session_id, chunk_index)
        created_final = False
        try:
            with advisory_file_lock(lock_path, timeout_seconds=5):
                with self.database.unit_of_work(write=False) as connection:
                    row = self.repository.get(connection, project_id, session_id)
                    if row is None:
                        raise self._not_found()
                    if row["state"] != "active":
                        raise DomainError(
                            "UPLOAD_SESSION_NOT_ACTIVE",
                            "The upload session is not accepting chunks.",
                            status_code=409,
                        )
                    existing = connection.execute(
                        """SELECT size_bytes, sha256 FROM upload_chunks
                           WHERE project_id = ? AND session_id = ? AND chunk_index = ?""",
                        (project_id, session_id, chunk_index),
                    ).fetchone()
                    if existing is not None:
                        if (
                            int(existing["size_bytes"]) == result.size_bytes
                            and str(existing["sha256"]) == result.sha256
                        ):
                            return self.repository.output(connection, row)
                        raise DomainError(
                            "UPLOAD_CHUNK_CONFLICT",
                            "A different chunk is already stored at this index.",
                            status_code=409,
                        )
                set_read_only(temp_path)
                StagedCommit(temp_path).finalize(final_path)
                created_final = True
                relative = self.workspace.relative_path(final_path)
                timestamp = utc_timestamp(self.clock.now())
                with self.database.unit_of_work() as connection:
                    current = self.repository.get(connection, project_id, session_id)
                    if current is None or current["state"] != "active":
                        raise DomainError(
                            "UPLOAD_SESSION_NOT_ACTIVE",
                            "The upload session is not accepting chunks.",
                            status_code=409,
                        )
                    self.repository.insert_chunk(
                        connection,
                        project_id=project_id,
                        session_id=session_id,
                        chunk_index=chunk_index,
                        size_bytes=result.size_bytes,
                        sha256=result.sha256,
                        stored_rel_path=relative,
                        created_at=timestamp,
                    )
                    output = self.repository.output(connection, current)
                return output
        except FileLockTimeout:
            raise DomainError(
                "DATABASE_BUSY",
                "The upload session is busy. Retry the chunk.",
                status_code=503,
                retryable=True,
            ) from None
        except sqlite3.Error as error:
            if created_final:
                self._remove_verified_chunk(final_path, result)
            raise_sqlite_error(error)
        except Exception:
            if created_final:
                self._remove_verified_chunk(final_path, result)
            raise
        finally:
            self._remove_file(temp_path)

    def finalize(self, project_id: str, session_id: str) -> JobRecord:
        now = utc_timestamp(self.clock.now())
        try:
            with self.database.unit_of_work() as connection:
                row = self.repository.get(connection, project_id, session_id)
                if row is None:
                    raise self._not_found()
                if row["state"] == "finalizing" and row["job_id"] is not None:
                    job = self.jobs.repository.get(connection, project_id, str(row["job_id"]))
                    if job is not None:
                        return job
                if row["state"] != "active":
                    raise DomainError(
                        "UPLOAD_SESSION_NOT_ACTIVE",
                        "The upload session cannot be finalized.",
                        status_code=409,
                    )
                chunks = self.repository.chunks(connection, project_id, session_id)
                expected_count = int(row["chunk_count"])
                if len(chunks) != expected_count or [
                    int(chunk["chunk_index"]) for chunk in chunks
                ] != list(range(expected_count)):
                    raise DomainError(
                        "UPLOAD_CHUNKS_MISSING",
                        "All upload chunks must be accepted before finalization.",
                        status_code=409,
                    )
                expected_size = int(row["expected_size_bytes"])
                for index, chunk in enumerate(chunks):
                    chunk_size = min(
                        int(row["chunk_size_bytes"]),
                        expected_size - index * int(row["chunk_size_bytes"]),
                    )
                    if int(chunk["size_bytes"]) != chunk_size or chunk["stored_rel_path"] is None:
                        raise DomainError(
                            "UPLOAD_CHUNKS_MISSING",
                            "The upload session contains an incomplete chunk.",
                            status_code=409,
                        )
                self.sources._require_project_active_in_transaction(connection, project_id)
                job = self.jobs.create_source_upload_in_transaction(
                    connection,
                    project_id=project_id,
                    source_id=str(row["source_id"]),
                    session_id=session_id,
                    now=now,
                )
                self.repository.set_state(
                    connection,
                    project_id=project_id,
                    session_id=session_id,
                    state="finalizing",
                    updated_at=now,
                    job_id=job.id,
                )
                return job
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def cancel(self, project_id: str, session_id: str) -> UploadSessionOut:
        pending_job_id: str | None = None
        try:
            with self.database.unit_of_work() as connection:
                row = self.repository.get(connection, project_id, session_id)
                if row is None:
                    raise self._not_found()
                state = str(row["state"])
                if state == "active":
                    now = utc_timestamp(self.clock.now())
                    self.repository.set_state(
                        connection,
                        project_id=project_id,
                        session_id=session_id,
                        state="cancelled",
                        updated_at=now,
                    )
                    self.repository.clear_chunk_paths(connection, project_id, session_id)
                    self.sources.mark_resumable_intake_failed_in_transaction(
                        connection,
                        project_id=project_id,
                        source_id=str(row["source_id"]),
                        failure_code="UPLOAD_CANCELLED",
                    )
                    result_row = self.repository.get(connection, project_id, session_id)
                    if result_row is None:
                        raise RuntimeError("Cancelled upload session disappeared.")
                    result = self.repository.output(connection, result_row)
                elif state == "finalizing" and row["job_id"] is not None:
                    pending_job_id = str(row["job_id"])
                    result = self.repository.output(connection, row)
                else:
                    return self.repository.output(connection, row)
            if pending_job_id is not None:
                job = self.jobs.cancel(project_id, pending_job_id)
                if job.state == "cancelled":
                    self._terminal_session(project_id, session_id, "cancelled", "UPLOAD_CANCELLED")
                    self._remove_session_directory(project_id, session_id)
                return self.get(project_id, session_id)
            self._remove_session_directory(project_id, session_id)
            return result
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def recover_expired(self) -> None:
        now = utc_timestamp(self.clock.now())
        try:
            with self.database.unit_of_work() as connection:
                expired = self.repository.expired(connection, now)
                for row in expired:
                    project_id = str(row["project_id"])
                    session_id = str(row["id"])
                    self.repository.set_state(
                        connection,
                        project_id=project_id,
                        session_id=session_id,
                        state="expired",
                        updated_at=now,
                    )
                    self.repository.clear_chunk_paths(connection, project_id, session_id)
                    self.sources.mark_resumable_intake_failed_in_transaction(
                        connection,
                        project_id=project_id,
                        source_id=str(row["source_id"]),
                        failure_code="UPLOAD_SESSION_EXPIRED",
                    )
                terminal = self.repository.terminal(connection)
            for row in (*expired, *terminal):
                try:
                    self._remove_session_directory(str(row["project_id"]), str(row["id"]))
                except OSError as error:
                    _LOGGER.warning(
                        "Upload session cleanup deferred; session_id=%s error_type=%s",
                        row["id"],
                        type(error).__name__,
                    )
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def handle_upload_job(self, job: JobRecord, context: Any) -> dict[str, Any]:
        session_id = str(job.payload.get("upload_session_id", ""))
        source_id = job.source_id
        try:
            with self.database.connection() as connection:
                row = self.repository.get_by_job(connection, job.project_id, job.id)
                if row is None:
                    raise JobFailure("UPLOAD_SESSION_NOT_FOUND")
                session_id = str(row["id"])
                source_id = str(row["source_id"])
                if row["state"] != "finalizing":
                    raise JobFailure("UPLOAD_SESSION_NOT_FINALIZING")
                chunks = self.repository.chunks(connection, job.project_id, session_id)
                session = self.repository.output(connection, row)

            existing_source = self.sources.get_for_project(job.project_id, source_id)
            if existing_source.status == "stored":
                self._finish_session(job.project_id, session_id, "completed")
                self._remove_session_directory(job.project_id, session_id)
                return self._source_result(existing_source)

            source_stage = self.workspace.staging_dir(job.project_id, source_id)
            source_stage.mkdir(parents=True, exist_ok=True)
            assembled = source_stage / "payload"
            self._remove_file(assembled)
            whole_hash = StreamingHasher(max_bytes=session.expected_size_bytes)
            next_progress = _COPY_BYTES * 16
            try:
                with assembled.open("xb") as destination:
                    for chunk_row in chunks:
                        context.checkpoint()
                        index = int(chunk_row["chunk_index"])
                        expected_path = self._chunk_path(
                            job.project_id, session_id, index
                        ).resolve()
                        relative = str(chunk_row["stored_rel_path"])
                        path = self.workspace.resolve_relative(relative).resolve(strict=True)
                        if path != expected_path or not path.is_file() or path.is_symlink():
                            raise JobFailure("UPLOAD_CHUNK_UNAVAILABLE")
                        chunk_hash = StreamingHasher(max_bytes=int(chunk_row["size_bytes"]))
                        with path.open("rb") as source:
                            while True:
                                block = source.read(_COPY_BYTES)
                                if not block:
                                    break
                                chunk_hash.update(block)
                                whole_hash.update(block)
                                destination.write(block)
                                if whole_hash.size_bytes >= next_progress:
                                    context.report(
                                        JobProgress(
                                            stage="validating",
                                            completed=whole_hash.size_bytes,
                                            total=session.expected_size_bytes,
                                            unit="bytes",
                                        )
                                    )
                                    next_progress += _COPY_BYTES * 16
                        actual_chunk = chunk_hash.result()
                        if actual_chunk.size_bytes != int(
                            chunk_row["size_bytes"]
                        ) or actual_chunk.sha256 != str(chunk_row["sha256"]):
                            raise JobFailure("UPLOAD_CHUNK_CORRUPT")
                    destination.flush()
                    os.fsync(destination.fileno())
            except JobFailure:
                raise
            except OSError:
                raise JobFailure("UPLOAD_STORAGE_FAILURE") from None

            full_hash = whole_hash.result()
            if full_hash.size_bytes != session.expected_size_bytes:
                raise JobFailure("UPLOAD_SIZE_MISMATCH")
            if session.expected_sha256 is not None and full_hash.sha256 != session.expected_sha256:
                raise JobFailure("UPLOAD_CHECKSUM_MISMATCH")
            try:
                detected_format = detect_source_format(session.original_name, assembled)
            except UnsupportedSourceFormatError:
                raise JobFailure("UNSUPPORTED_FORMAT") from None
            set_read_only(assembled)
            context.checkpoint()
            stored = self.sources.finalize_resumable_staged_file(
                project_id=job.project_id,
                source_id=source_id,
                original_name=session.original_name,
                staged_path=assembled,
                hash_result=full_hash,
                detected_format=detected_format,
                on_stored=lambda connection: self._mark_session_completed_in_transaction(
                    connection, job.project_id, session_id
                ),
            )
            try:
                self._remove_session_directory(job.project_id, session_id)
            except OSError as error:
                _LOGGER.warning(
                    "Completed upload chunk cleanup deferred; session_id=%s error_type=%s",
                    session_id,
                    type(error).__name__,
                )
            return self._source_result(stored)
        except JobCancelled:
            if session_id:
                self._terminal_session(job.project_id, session_id, "cancelled", "UPLOAD_CANCELLED")
                self._remove_file(self.workspace.staging_dir(job.project_id, source_id) / "payload")
                self._remove_session_directory(job.project_id, session_id)
            raise
        except JobLeaseLost:
            raise
        except JobFailure as error:
            if session_id:
                self._terminal_session(job.project_id, session_id, "failed", error.code)
                self._remove_file(self.workspace.staging_dir(job.project_id, source_id) / "payload")
                self._remove_session_directory(job.project_id, session_id)
            raise
        except Exception:
            if session_id:
                self._terminal_session(
                    job.project_id, session_id, "failed", "UPLOAD_FINALIZATION_FAILED"
                )
                self._remove_file(self.workspace.staging_dir(job.project_id, source_id) / "payload")
                self._remove_session_directory(job.project_id, session_id)
            raise JobFailure("UPLOAD_FINALIZATION_FAILED") from None

    def _terminal_session(
        self, project_id: str, session_id: str, state: UploadSessionState, failure_code: str
    ) -> None:
        now = utc_timestamp(self.clock.now())
        try:
            with self.database.unit_of_work() as connection:
                row = self.repository.get(connection, project_id, session_id)
                if row is None:
                    return
                if row["state"] in {"completed", "failed", "cancelled", "expired"}:
                    return
                self.repository.set_state(
                    connection,
                    project_id=project_id,
                    session_id=session_id,
                    state=state,
                    updated_at=now,
                )
                self.repository.clear_chunk_paths(connection, project_id, session_id)
                self.sources.mark_resumable_intake_failed_in_transaction(
                    connection,
                    project_id=project_id,
                    source_id=str(row["source_id"]),
                    failure_code=failure_code,
                )
        except sqlite3.Error:
            raise JobFailure("UPLOAD_STATE_UPDATE_FAILED") from None

    def _finish_session(self, project_id: str, session_id: str, state: UploadSessionState) -> None:
        now = utc_timestamp(self.clock.now())
        try:
            with self.database.unit_of_work() as connection:
                self.repository.set_state(
                    connection,
                    project_id=project_id,
                    session_id=session_id,
                    state=state,
                    updated_at=now,
                )
                self.repository.clear_chunk_paths(connection, project_id, session_id)
        except sqlite3.Error:
            raise JobFailure("UPLOAD_STATE_UPDATE_FAILED") from None

    def _mark_session_completed_in_transaction(
        self, connection: sqlite3.Connection, project_id: str, session_id: str
    ) -> None:
        if not connection.in_transaction:
            raise RuntimeError("Upload publication requires the Source transaction.")
        row = self.repository.get(connection, project_id, session_id)
        if row is None or row["state"] not in {"finalizing", "completed"}:
            raise RuntimeError("The upload session is not finalizing.")
        self.repository.set_state(
            connection,
            project_id=project_id,
            session_id=session_id,
            state="completed",
            updated_at=utc_timestamp(self.clock.now()),
        )
        self.repository.clear_chunk_paths(connection, project_id, session_id)

    def _check_capacity(
        self, connection: sqlite3.Connection, project_id: str, expected_size: int
    ) -> None:
        if expected_size <= 0:
            raise DomainError(
                "VALIDATION_ERROR", "The file size must be greater than zero.", status_code=422
            )
        active_total = int(
            connection.execute(
                "SELECT COUNT(*) FROM upload_sessions WHERE state IN ('active', 'finalizing')"
            ).fetchone()[0]
        )
        active_project = int(
            connection.execute(
                """SELECT COUNT(*) FROM upload_sessions WHERE project_id = ?
               AND state IN ('active', 'finalizing')""",
                (project_id,),
            ).fetchone()[0]
        )
        if (
            active_total >= self.settings.max_active_upload_sessions
            or active_project >= self.settings.max_active_uploads_per_project
        ):
            raise DomainError(
                "UPLOAD_CAPACITY_REACHED",
                "The configured concurrent upload limit has been reached.",
                status_code=409,
            )
        project_used = int(
            connection.execute(
                """SELECT COALESCE(SUM(size_bytes), 0) FROM source_files
               WHERE project_id = ? AND status = 'stored'""",
                (project_id,),
            ).fetchone()[0]
        )
        project_reserved = int(
            connection.execute(
                """SELECT COALESCE(SUM(expected_size_bytes), 0) FROM upload_sessions
               WHERE project_id = ? AND state IN ('active', 'finalizing')""",
                (project_id,),
            ).fetchone()[0]
        )
        workspace_used = int(
            connection.execute(
                "SELECT COALESCE(SUM(size_bytes), 0) FROM source_files WHERE status = 'stored'"
            ).fetchone()[0]
        )
        workspace_reserved = int(
            connection.execute(
                """SELECT COALESCE(SUM(expected_size_bytes), 0) FROM upload_sessions
               WHERE state IN ('active', 'finalizing')"""
            ).fetchone()[0]
        )
        if (
            project_used + project_reserved + expected_size
            > self.settings.project_storage_budget_bytes
        ):
            raise DomainError(
                "PROJECT_STORAGE_BUDGET_EXCEEDED",
                "The Project storage budget would be exceeded.",
                status_code=507,
            )
        if (
            workspace_used + workspace_reserved + expected_size
            > self.settings.workspace_storage_budget_bytes
        ):
            raise DomainError(
                "WORKSPACE_STORAGE_BUDGET_EXCEEDED",
                "The workspace storage budget would be exceeded.",
                status_code=507,
            )
        try:
            free = shutil.disk_usage(self.workspace.root).free
        except OSError:
            raise DomainError(
                "STORAGE_UNAVAILABLE", "Workspace storage is unavailable.", status_code=507
            ) from None
        if free - expected_size * 2 - self.settings.minimum_free_disk_bytes < 0:
            raise DomainError(
                "DISK_SPACE_INSUFFICIENT",
                "There is not enough free space for resumable upload and finalization.",
                status_code=507,
            )

    def _chunk_directory(self, project_id: str, session_id: str) -> Path:
        return self.workspace.staging_dir(project_id, session_id) / "chunks"

    def _chunk_path(self, project_id: str, session_id: str, index: int) -> Path:
        return self._chunk_directory(project_id, session_id) / f"{index:08d}.chunk"

    def _remove_session_directory(self, project_id: str, session_id: str) -> None:
        staging_path = self.workspace.project_dir(project_id) / "staging"
        candidate = staging_path / session_id
        workspace_root = self.workspace.root.resolve()
        if any(
            path.is_symlink()
            for path in (
                self.workspace.root,
                self.workspace.root / "projects",
                self.workspace.project_dir(project_id),
                staging_path,
                candidate,
            )
        ):
            raise OSError("Refusing to clean an upload session through a symbolic link.")
        project_staging = staging_path.resolve()
        candidate_resolved = candidate.resolve()
        if (
            not project_staging.is_relative_to(workspace_root)
            or candidate_resolved.parent != project_staging
            or candidate_resolved == project_staging
        ):
            raise RuntimeError("Upload cleanup path is outside Project staging.")
        if not candidate.exists():
            return
        self._remove_session_tree(candidate)

    @classmethod
    def _remove_session_tree(cls, path: Path) -> None:
        if path.is_symlink():
            path.unlink()
            return
        if path.is_dir():
            with os.scandir(path) as entries:
                children = [Path(entry.path) for entry in entries]
            for child in children:
                cls._remove_session_tree(child)
            path.rmdir()
            return
        cls._remove_file(path)

    @staticmethod
    def _remove_file(path: Path) -> None:
        try:
            if path.is_symlink() or not path.is_file():
                return
            try:
                path.unlink()
            except PermissionError:
                path.chmod(stat.S_IREAD | stat.S_IWRITE)
                path.unlink()
        except FileNotFoundError:
            return

    @classmethod
    def _remove_verified_chunk(cls, path: Path, expected: HashResult) -> None:
        if not path.is_file() or path.is_symlink() or path.stat().st_size != expected.size_bytes:
            return
        hasher = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(_COPY_BYTES), b""):
                hasher.update(block)
        if hasher.hexdigest() == expected.sha256:
            cls._remove_file(path)

    @staticmethod
    def _safe_original_name(value: str) -> str:
        from app.core.paths import sanitise_filename

        safe = sanitise_filename(value)
        if not safe or safe in {".", ".."}:
            raise DomainError(
                "VALIDATION_ERROR", "The original filename is invalid.", status_code=422
            )
        return safe

    @staticmethod
    def _source_result(source: Any) -> dict[str, Any]:
        return {
            "source_id": source.id,
            "size_bytes": source.size_bytes,
            "sha256": source.sha256,
        }

    @staticmethod
    def _not_found() -> DomainError:
        return DomainError(
            "UPLOAD_SESSION_NOT_FOUND",
            "The upload session was not found in this Project.",
            status_code=404,
        )
