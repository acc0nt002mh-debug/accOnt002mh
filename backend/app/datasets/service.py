from __future__ import annotations

import logging
import shutil
import sqlite3
import unicodedata
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from app.config import Settings
from app.core.canonical_json import sha256
from app.core.clock import SystemClock, utc_timestamp
from app.core.errors import DomainError
from app.core.hashing import HashResult, StreamingHasher
from app.core.ids import new_ulid
from app.datasets.conversion import (
    CheckpointContext,
    DuckDBConversionEngine,
    EmptyDatasetOutputError,
)
from app.datasets.models import (
    ColumnSchema,
    DatasetCreateIn,
    DatasetSummary,
    DatasetVersion,
    DatasetVersionDetail,
)
from app.datasets.repository import (
    DatasetRepository,
    PublicationAttemptLost,
    PublicationCancelled,
)
from app.deletion.gc import artifact_path_is_referenced, safe_artifact_path, unlink_artifact_file
from app.jobs.diagnostics import capture_failure, safe_phase
from app.jobs.models import JobProgress, JobRecord
from app.jobs.worker import JobCancelled, JobFailure, JobLeaseLost
from app.projects.models import DatasetVersionWorkflowOut
from app.storage.commit import StagedCommit
from app.storage.locks import ProjectWriterLock
from app.storage.sqlite import Database
from app.storage.workspace import Workspace

_LOGGER = logging.getLogger("xagenticdb.datasets")
_COPY_CHUNK_BYTES = 1024 * 1024
_CHECKPOINT_INTERVAL_BYTES = 64 * 1024 * 1024
_MIN_DUCKDB_TEMP_BYTES = 128 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class _StoredSource:
    project_id: str
    source_id: str
    relative_path: str
    original_name: str
    size_bytes: int
    sha256: str
    detected_format: str
    path: Path


class DatasetService:
    """Runs local conversion and atomically registers verified immutable versions."""

    def __init__(
        self,
        database: Database,
        workspace: Workspace,
        settings: Settings,
        repository: DatasetRepository | None = None,
    ) -> None:
        self.database = database
        self.workspace = workspace
        self.settings = settings
        self.repository = repository or DatasetRepository()

    def handle_conversion(self, job: JobRecord, context: CheckpointContext) -> dict[str, Any]:
        writer_lock = ProjectWriterLock(self.workspace.project_writer_lock_path(job.project_id))
        writer_lock.acquire_with_checkpoint(context.checkpoint)
        try:
            return self._handle_conversion_locked(job, context)
        finally:
            writer_lock.release()

    def _handle_conversion_locked(
        self, job: JobRecord, context: CheckpointContext
    ) -> dict[str, Any]:
        try:
            dataset_id = self._job_dataset_id(job)
            if not self._dataset_exists(job.project_id, dataset_id):
                raise JobFailure("DATASET_NOT_FOUND")
            context.report_phase("source_loading")
            existing = self._published_for_job(job.project_id, job.id)
            if existing is not None:
                if existing.dataset_id != dataset_id:
                    raise JobFailure("DATASET_IDENTITY_MISMATCH")
                return self._job_result(existing)
            self._cleanup_other_pending_attempts(
                job.project_id,
                job.id,
                job.fencing_token,
                utc_timestamp(context.service.clock.now()),
            )
            context.checkpoint()
            source = self._load_stored_source(job.project_id, job.source_id)
            if source.detected_format not in {"csv", "tsv", "ndjson", "parquet"}:
                raise JobFailure("SOURCE_FORMAT_UNSUPPORTED")
            context.report_phase("source_integrity_check")
            source_hash = self._hash_source(source, context)
            self._require_source_hash(source, source_hash)
            if source.detected_format == "parquet":
                context.report_phase("existing_parquet_validation")
                return self._publish_existing_parquet(job, source, context)
            context.report(
                JobProgress(
                    stage="validating",
                    completed=source.size_bytes,
                    total=source.size_bytes,
                    unit="bytes",
                )
            )

            context.report_phase("resource_preflight")
            temp_limit = self._available_temp_budget(source.size_bytes)
            stage_root = (
                self.workspace.staging_dir(job.project_id, job.id) / f"attempt-{job.fencing_token}"
            )
            stage_root.mkdir(parents=True, exist_ok=False)
            raw_path = stage_root / "raw-text.parquet"
            typed_path = stage_root / "typed.parquet"
            duckdb_temp = stage_root / "duckdb-temp"
            try:
                context.report(JobProgress(stage="converting", completed=0, total=0, unit="items"))
                engine = DuckDBConversionEngine(
                    memory_limit=self.settings.conversion_memory_limit,
                    temp_directory_limit_bytes=temp_limit,
                    threads=self.settings.conversion_threads,
                )
                if source.detected_format == "ndjson":
                    report = engine.run_ndjson(
                        source.path, raw_path, typed_path, duckdb_temp, context
                    )
                else:
                    report = engine.run(source.path, raw_path, typed_path, duckdb_temp, context)
                context.report(JobProgress(stage="verifying", completed=0, total=0, unit="items"))
                context.report_phase("raw_parquet_validation")
                raw_rows, raw_schema = engine.validate_parquet(raw_path)
                context.report_phase("typed_parquet_validation")
                typed_rows, typed_schema = engine.validate_parquet(typed_path, report.schema)
                if raw_rows != report.row_count or typed_rows != report.row_count:
                    raise ValueError("Full Parquet scan row counts do not match the census.")
                if len(raw_schema) != len(report.schema) or len(typed_schema) != len(report.schema):
                    raise ValueError("Full Parquet scan column counts do not match the census.")
                for field in raw_schema:
                    if field["type"] != "string":
                        raise ValueError("The Raw Text Parquet stage contains a non-text field.")
                context.checkpoint()
                context.report_phase("source_revalidation")
                after_hash = self._hash_source(source, context)
                self._require_source_hash(source, after_hash)

                context.report_phase("artifact_hashing")
                raw_hash = self._hash_file(raw_path, context)
                typed_hash = self._hash_file(typed_path, context)
                timestamp = utc_timestamp(SystemClock().now())
                raw_id = new_ulid()
                typed_id = new_ulid()
                version_id = new_ulid()
                profile_id = new_ulid()
                context_id = new_ulid()
                raw_final = (
                    self.workspace.artifacts_dir(job.project_id, "raw_text_parquet", raw_id)
                    / "data.parquet"
                )
                typed_final = (
                    self.workspace.artifacts_dir(job.project_id, "typed_parquet", typed_id)
                    / "data.parquet"
                )
                raw_rel = self.workspace.relative_path(raw_final)
                typed_rel = self.workspace.relative_path(typed_final)
                schema_fingerprint = sha256(
                    [column.model_dump(mode="json") for column in report.schema]
                )
                manifest = {
                    "schema_version": 1,
                    "conversion_engine": "duckdb",
                    "duckdb_version": self._duckdb_version(),
                    "source_format": source.detected_format,
                    "source_sha256": source.sha256,
                    "source_size_bytes": source.size_bytes,
                    "encoding": report.dialect["encoding"],
                    "dialect": report.dialect,
                    "schema_policy": "raw_text_then_full_data_census_v1",
                    "malformed_record_policy": "fail",
                    "null_policy": {
                        "null_token": r"\N",
                        "empty_string": "preserved_as_empty_varchar",
                    },
                    "row_count": report.row_count,
                    "column_count": len(report.schema),
                    "schema_fingerprint": schema_fingerprint,
                    "duckdb_settings": {
                        "memory_limit": self.settings.conversion_memory_limit,
                        "threads": self.settings.conversion_threads,
                        "max_temp_directory_size_bytes": temp_limit,
                    },
                    "raw_text_artifact": {
                        "id": raw_id,
                        "relative_path": raw_rel,
                        "size_bytes": raw_hash.size_bytes,
                        "sha256": raw_hash.sha256,
                    },
                    "typed_artifact": {
                        "id": typed_id,
                        "relative_path": typed_rel,
                        "size_bytes": typed_hash.size_bytes,
                        "sha256": typed_hash.sha256,
                    },
                    "profile": report.profile,
                }
                context_payload = self._intelligence_context(
                    job, version_id, source, report.schema, report.row_count, report.profile
                )
                context.report(JobProgress(stage="publishing", completed=0, total=0, unit="items"))
                context.report_phase("publication")
                context.checkpoint()
                self._insert_pending_artifacts(
                    job,
                    context,
                    artifacts=(
                        {
                            "id": raw_id,
                            "kind": "raw_text_parquet",
                            "stored_rel_path": raw_rel,
                            "size_bytes": raw_hash.size_bytes,
                            "sha256": raw_hash.sha256,
                        },
                        {
                            "id": typed_id,
                            "kind": "typed_parquet",
                            "stored_rel_path": typed_rel,
                            "size_bytes": typed_hash.size_bytes,
                            "sha256": typed_hash.sha256,
                        },
                    ),
                    created_at=timestamp,
                )
                StagedCommit(raw_path).finalize(raw_final)
                StagedCommit(typed_path).finalize(typed_final)
                context.checkpoint()
                try:
                    with self.database.unit_of_work() as connection:
                        version = self.repository.publish_version(
                            connection,
                            project_id=job.project_id,
                            source_id=job.source_id,
                            job_id=job.id,
                            worker_id=context.worker_id,
                            fencing_token=job.fencing_token,
                            checked_at=utc_timestamp(context.service.clock.now()),
                            dataset_id=dataset_id,
                            version_id=version_id,
                            raw_artifact_id=raw_id,
                            parquet_artifact_id=typed_id,
                            source_sha256=source.sha256,
                            row_count=report.row_count,
                            schema=report.schema,
                            manifest=manifest,
                            profile_id=profile_id,
                            profile=report.profile,
                            context_id=context_id,
                            context=context_payload,
                            created_at=timestamp,
                        )
                except PublicationCancelled as error:
                    raise JobCancelled from error
                except PublicationAttemptLost as error:
                    raise JobLeaseLost from error
                return self._job_result(version)
            finally:
                self._remove_owned_directory(stage_root)
        except (JobCancelled, JobLeaseLost):
            self._cleanup_pending_for_attempt(job.project_id, job.id, job.fencing_token)
            raise
        except JobFailure:
            self._cleanup_pending_for_attempt(job.project_id, job.id, job.fencing_token)
            raise
        except Exception as error:
            phase = getattr(context, "phase", None)
            try:
                self._cleanup_pending_for_attempt(job.project_id, job.id, job.fencing_token)
            except Exception as cleanup_error:
                cleanup_details = capture_failure(cleanup_error, conversion=True)
                _LOGGER.error(
                    "Conversion cleanup failed; job_id=%s failure_stage=%s "
                    "error_category=%s exception_type=%s safe_stack_frames=%s",
                    job.id,
                    phase or "unknown",
                    cleanup_details.error_category,
                    cleanup_details.exception_type,
                    cleanup_details.stack_frames,
                )
            raise JobFailure.from_exception(
                (
                    "EMPTY_DATASET_OUTPUT"
                    if isinstance(error, EmptyDatasetOutputError)
                    else "CONVERSION_FAILED"
                ),
                error,
                failure_stage=safe_phase(phase),
            ) from None

    def _publish_existing_parquet(
        self, job: JobRecord, source: _StoredSource, context: CheckpointContext
    ) -> dict[str, Any]:
        dataset_id = self._job_dataset_id(job)
        schema, row_count, profile = DuckDBConversionEngine.inspect_existing_parquet(
            source.path, context
        )
        if not schema:
            raise JobFailure("PARQUET_SCHEMA_UNSUPPORTED")
        self._require_source_hash(source, self._hash_source(source, context))
        timestamp = utc_timestamp(SystemClock().now())
        artifact_id = new_ulid()
        version_id = new_ulid()
        artifact = {
            "id": artifact_id,
            "kind": "typed_parquet",
            "stored_rel_path": source.relative_path,
            "size_bytes": source.size_bytes,
            "sha256": source.sha256,
            "owns_file": False,
        }
        manifest = {
            "schema_version": 1,
            "conversion_engine": "pyarrow_validation",
            "pyarrow_version": self._pyarrow_version(),
            "source_format": "parquet",
            "source_sha256": source.sha256,
            "source_size_bytes": source.size_bytes,
            "schema_policy": "existing_parquet_preserved_v1",
            "validation": "full_batch_decode",
            "source_schema": [item.model_dump(mode="json") for item in schema],
            "row_count": row_count,
            "column_count": len(schema),
            "typed_artifact": {
                "id": artifact_id,
                "relative_path": source.relative_path,
                "size_bytes": source.size_bytes,
                "sha256": source.sha256,
                "references_original_source": True,
            },
            "profile": profile,
        }
        context_payload = self._intelligence_context(
            job, version_id, source, schema, row_count, profile
        )
        context.report(JobProgress(stage="publishing", completed=0, total=0, unit="items"))
        context.checkpoint()
        self._insert_pending_artifacts(job, context, artifacts=(artifact,), created_at=timestamp)
        try:
            with self.database.unit_of_work() as connection:
                version = self.repository.publish_version(
                    connection,
                    project_id=job.project_id,
                    source_id=job.source_id,
                    job_id=job.id,
                    worker_id=context.worker_id,
                    fencing_token=job.fencing_token,
                    checked_at=utc_timestamp(context.service.clock.now()),
                    dataset_id=dataset_id,
                    version_id=version_id,
                    raw_artifact_id=None,
                    parquet_artifact_id=artifact_id,
                    source_sha256=source.sha256,
                    row_count=row_count,
                    schema=schema,
                    manifest=manifest,
                    profile_id=new_ulid(),
                    profile=profile,
                    context_id=new_ulid(),
                    context=context_payload,
                    created_at=timestamp,
                )
        except PublicationCancelled as error:
            raise JobCancelled from error
        except PublicationAttemptLost as error:
            raise JobLeaseLost from error
        return self._job_result(version)

    def recover_pending_artifacts(self) -> None:
        try:
            now = utc_timestamp(SystemClock().now())
            with self.database.connection() as connection:
                attempts = self.repository.stale_pending_attempts(connection, now)
        except sqlite3.Error:
            _LOGGER.error("Pending artifact recovery query failed.")
            return
        for project_id, job_id, fencing_token in attempts:
            writer_lock = ProjectWriterLock(self.workspace.project_writer_lock_path(project_id))
            if not writer_lock.try_acquire():
                continue
            try:
                self._cleanup_pending_for_attempt(
                    project_id, job_id, fencing_token, stale_only=True, checked_at=now
                )
            finally:
                writer_lock.release()

    def list_datasets(self, project_id: str) -> tuple[DatasetSummary, ...]:
        try:
            with self.database.unit_of_work(write=False) as connection:
                if (
                    connection.execute(
                        "SELECT 1 FROM projects WHERE id = ?", (project_id,)
                    ).fetchone()
                    is None
                ):
                    raise DomainError(
                        "PROJECT_NOT_FOUND", "The requested Project was not found.", status_code=404
                    )
                return self.repository.list_datasets(connection, project_id)
        except sqlite3.Error as error:
            from app.core.sqlite_errors import raise_sqlite_error

            raise_sqlite_error(error)

    def create_dataset(self, project_id: str, request: DatasetCreateIn) -> DatasetSummary:
        now = utc_timestamp(SystemClock().now())
        name_key = unicodedata.normalize("NFC", request.name).casefold()
        try:
            with self.database.unit_of_work() as connection:
                project = connection.execute(
                    "SELECT status FROM projects WHERE id = ?", (project_id,)
                ).fetchone()
                if project is None:
                    raise self._project_not_found()
                if str(project["status"]) != "active":
                    raise DomainError(
                        "PROJECT_ARCHIVED",
                        "Archived Projects cannot create Datasets.",
                        status_code=409,
                    )
                duplicate = connection.execute(
                    "SELECT 1 FROM datasets WHERE project_id = ? AND name_key = ?",
                    (project_id, name_key),
                ).fetchone()
                if duplicate is not None:
                    raise DomainError(
                        "DATASET_NAME_EXISTS",
                        "A Dataset with this name already exists in the Project.",
                        status_code=409,
                    )
                return self.repository.create_dataset(
                    connection,
                    dataset_id=new_ulid(),
                    project_id=project_id,
                    name=request.name,
                    name_key=name_key,
                    description=request.description,
                    created_at=now,
                )
        except sqlite3.Error as error:
            from app.core.sqlite_errors import raise_sqlite_error

            raise_sqlite_error(error)

    def get_dataset(self, project_id: str, dataset_id: str) -> DatasetSummary:
        try:
            with self.database.unit_of_work(write=False) as connection:
                dataset = self.repository.get_dataset(connection, project_id, dataset_id)
                if dataset is None:
                    raise self._dataset_not_found()
                return dataset
        except sqlite3.Error as error:
            from app.core.sqlite_errors import raise_sqlite_error

            raise_sqlite_error(error)

    def list_dataset_versions(self, project_id: str, dataset_id: str) -> tuple[DatasetVersion, ...]:
        try:
            with self.database.unit_of_work(write=False) as connection:
                versions = self.repository.list_versions(connection, project_id, dataset_id)
                if versions is None:
                    raise self._dataset_not_found()
                return versions
        except sqlite3.Error as error:
            from app.core.sqlite_errors import raise_sqlite_error

            raise_sqlite_error(error)

    def _dataset_exists(self, project_id: str, dataset_id: str) -> bool:
        with self.database.connection() as connection:
            return (
                connection.execute(
                    "SELECT 1 FROM datasets WHERE project_id = ? AND id = ?",
                    (project_id, dataset_id),
                ).fetchone()
                is not None
            )

    @staticmethod
    def _job_dataset_id(job: JobRecord) -> str:
        dataset_id = job.payload.get("dataset_id")
        if not isinstance(dataset_id, str) or len(dataset_id) != 26:
            raise JobFailure("DATASET_IDENTITY_MISSING")
        return dataset_id

    @staticmethod
    def _project_not_found() -> DomainError:
        return DomainError(
            "PROJECT_NOT_FOUND", "The requested Project was not found.", status_code=404
        )

    @staticmethod
    def _dataset_not_found() -> DomainError:
        return DomainError(
            "DATASET_NOT_FOUND",
            "The requested Dataset was not found in this Project.",
            status_code=404,
        )

    def project_counts(
        self, project_id: str, connection: sqlite3.Connection | None = None
    ) -> tuple[int, int]:
        try:
            from app.datasets.workflow import CanonicalDataWorkflowProvider

            if connection is not None:
                dataset_count = int(
                    connection.execute(
                        "SELECT COUNT(*) FROM datasets WHERE project_id = ?", (project_id,)
                    ).fetchone()[0]
                )
                valid_versions = CanonicalDataWorkflowProvider.count_valid_versions(
                    connection, project_id, self.repository
                )
            else:
                with self.database.unit_of_work(write=False) as owned_connection:
                    dataset_count = int(
                        owned_connection.execute(
                            "SELECT COUNT(*) FROM datasets WHERE project_id = ?", (project_id,)
                        ).fetchone()[0]
                    )
                    valid_versions = CanonicalDataWorkflowProvider.count_valid_versions(
                        owned_connection, project_id, self.repository
                    )
            return dataset_count, valid_versions
        except sqlite3.Error as error:
            from app.core.sqlite_errors import raise_sqlite_error

            raise_sqlite_error(error)

    def get_version_detail(
        self, project_id: str, dataset_id: str, version_id: str
    ) -> DatasetVersionDetail:
        try:
            with self.database.unit_of_work(write=False) as connection:
                detail = self.repository.version_detail(
                    connection, project_id, dataset_id, version_id
                )
                if detail is None:
                    raise DomainError(
                        "DATASET_VERSION_NOT_FOUND",
                        "The requested Dataset Version was not found in this Project.",
                        status_code=404,
                    )
                return DatasetVersionDetail.model_validate(detail)
        except sqlite3.Error as error:
            from app.core.sqlite_errors import raise_sqlite_error

            raise_sqlite_error(error)

    def get_version_workflow(
        self, project_id: str, dataset_id: str, version_id: str
    ) -> DatasetVersionWorkflowOut:
        """Return a Project/Dataset/Version-scoped derived workflow read model."""
        from app.datasets.workflow import CanonicalDataWorkflowProvider

        return CanonicalDataWorkflowProvider(self.database, self.repository).version_workflow(
            project_id, dataset_id, version_id
        )

    def _load_stored_source(self, project_id: str, source_id: str) -> _StoredSource:
        try:
            with self.database.connection() as connection:
                row = connection.execute(
                    """SELECT project_id, id, stored_rel_path, original_name, size_bytes,
                              sha256, detected_format, status
                       FROM source_files WHERE project_id = ? AND id = ?""",
                    (project_id, source_id),
                ).fetchone()
        except sqlite3.Error:
            raise JobFailure("SOURCE_LOOKUP_FAILED") from None
        if row is None:
            raise JobFailure("SOURCE_NOT_FOUND")
        if row["status"] != "stored":
            raise JobFailure("SOURCE_NOT_READY")
        if row["stored_rel_path"] is None or row["size_bytes"] is None or row["sha256"] is None:
            raise JobFailure("SOURCE_INTEGRITY_METADATA_MISSING")
        relative = str(row["stored_rel_path"])
        posix = PurePosixPath(relative)
        windows = PureWindowsPath(relative)
        if (
            posix.is_absolute()
            or windows.is_absolute()
            or windows.drive
            or ":" in relative
            or ".." in posix.parts
            or ".." in windows.parts
        ):
            raise JobFailure("SOURCE_PATH_INVALID")
        try:
            path = self.workspace.resolve_relative(relative).resolve(strict=True)
            originals = self.workspace.originals_dir(project_id).resolve(strict=True)
        except (OSError, RuntimeError, ValueError):
            raise JobFailure("SOURCE_ARTIFACT_UNAVAILABLE") from None
        if not path.is_file() or not path.is_relative_to(originals):
            raise JobFailure("SOURCE_ARTIFACT_UNAVAILABLE")
        size_bytes = int(row["size_bytes"])
        if size_bytes > self.settings.max_source_file_bytes:
            raise JobFailure("SOURCE_TOO_LARGE")
        return _StoredSource(
            project_id=project_id,
            source_id=source_id,
            relative_path=relative,
            original_name=str(row["original_name"]),
            size_bytes=size_bytes,
            sha256=str(row["sha256"]),
            detected_format=str(row["detected_format"]),
            path=path,
        )

    def _available_temp_budget(self, source_size: int) -> int:
        try:
            free = shutil.disk_usage(self.workspace.root).free
        except OSError:
            raise JobFailure("STORAGE_UNAVAILABLE") from None
        output_reserve = source_size * 2
        remaining = free - output_reserve - self.settings.minimum_free_disk_bytes
        if remaining < _MIN_DUCKDB_TEMP_BYTES:
            raise JobFailure("INSUFFICIENT_DISK_SPACE")
        return min(self.settings.conversion_temp_directory_limit_bytes, remaining)

    def _hash_source(self, source: _StoredSource, context: CheckpointContext) -> HashResult:
        try:
            result = self._hash_path(
                source.path, context, max_bytes=self.settings.max_source_file_bytes
            )
        except OSError:
            raise JobFailure("SOURCE_ARTIFACT_UNAVAILABLE") from None
        self._require_source_hash(source, result)
        return result

    @staticmethod
    def _require_source_hash(source: _StoredSource, result: HashResult) -> None:
        if result.size_bytes != source.size_bytes or result.sha256 != source.sha256:
            raise JobFailure("SOURCE_INTEGRITY_MISMATCH")

    @staticmethod
    def _hash_path(
        path: Path, context: CheckpointContext, *, max_bytes: int | None = None
    ) -> HashResult:
        hasher = StreamingHasher()
        next_checkpoint = _CHECKPOINT_INTERVAL_BYTES
        with path.open("rb") as stream:
            while True:
                chunk = stream.read(_COPY_CHUNK_BYTES)
                if not chunk:
                    return hasher.result()
                hasher.update(chunk)
                if max_bytes is not None and hasher.size_bytes > max_bytes:
                    raise JobFailure("SOURCE_TOO_LARGE")
                if hasher.size_bytes >= next_checkpoint:
                    context.checkpoint()
                    next_checkpoint += _CHECKPOINT_INTERVAL_BYTES

    @staticmethod
    def _hash_file(path: Path, context: CheckpointContext) -> HashResult:
        return DatasetService._hash_path(path, context)

    def _insert_pending_artifacts(
        self,
        job: JobRecord,
        context: CheckpointContext,
        *,
        artifacts: tuple[dict[str, Any], ...],
        created_at: str,
    ) -> None:
        try:
            with self.database.unit_of_work() as connection:
                self.repository.insert_pending_artifacts(
                    connection,
                    project_id=job.project_id,
                    source_id=job.source_id,
                    job_id=job.id,
                    worker_id=context.worker_id,
                    fencing_token=job.fencing_token,
                    checked_at=utc_timestamp(context.service.clock.now()),
                    artifacts=artifacts,
                    created_at=created_at,
                )
        except PublicationCancelled as error:
            raise JobCancelled from error
        except PublicationAttemptLost as error:
            raise JobLeaseLost from error
        except sqlite3.Error:
            raise JobFailure("ARTIFACT_REGISTRATION_FAILED") from None

    def _cleanup_other_pending_attempts(
        self, project_id: str, job_id: str, current_fencing_token: int, checked_at: str
    ) -> None:
        try:
            with self.database.connection() as connection:
                attempts = self.repository.pending_attempts_for_job(connection, project_id, job_id)
        except sqlite3.Error:
            _LOGGER.error("Could not inspect pending artifact attempts; job_id=%s", job_id)
            return
        for fencing_token in attempts:
            if fencing_token != current_fencing_token:
                self._cleanup_pending_for_attempt(
                    project_id,
                    job_id,
                    fencing_token,
                    stale_only=True,
                    checked_at=checked_at,
                )

    def _cleanup_pending_for_attempt(
        self,
        project_id: str,
        job_id: str,
        fencing_token: int,
        *,
        stale_only: bool = False,
        checked_at: str | None = None,
    ) -> None:
        try:
            with self.database.connection() as connection:
                rows = self.repository.pending_artifacts_for_attempt(
                    connection, project_id, job_id, fencing_token
                )
        except sqlite3.Error:
            _LOGGER.error("Could not inspect pending artifacts; job_id=%s", job_id)
            return
        for row in rows:
            artifact_id = str(row["id"])
            owns_file = bool(row["owns_file"])
            stored_rel_path = str(row["stored_rel_path"])
            if owns_file:
                try:
                    expected_rel_path = (
                        f"projects/{project_id}/artifacts/{row['kind']}/{artifact_id}/data.parquet"
                    )
                    if stored_rel_path != expected_rel_path:
                        _LOGGER.error(
                            "Pending artifact path does not match generated location; "
                            "artifact_id=%s",
                            artifact_id,
                        )
                        continue
                    safe_artifact_path(self.workspace, project_id, stored_rel_path)
                except (OSError, RuntimeError, ValueError) as error:
                    details = capture_failure(error, conversion=True)
                    _LOGGER.error(
                        "Pending artifact cleanup path validation failed; artifact_id=%s "
                        "error_category=%s exception_type=%s safe_stack_frames=%s",
                        artifact_id,
                        details.error_category,
                        details.exception_type,
                        details.stack_frames,
                    )
                    continue
            try:
                with self.database.unit_of_work() as connection:
                    if owns_file and artifact_path_is_referenced(
                        connection,
                        stored_rel_path,
                        excluding_artifact_id=artifact_id,
                    ):
                        _LOGGER.error(
                            "Pending artifact path is referenced by another record; artifact_id=%s",
                            artifact_id,
                        )
                        continue
                    claimed = self.repository.claim_pending_artifact_cleanup(
                        connection,
                        project_id=project_id,
                        job_id=job_id,
                        artifact_id=artifact_id,
                        fencing_token=fencing_token,
                        checked_at=checked_at or utc_timestamp(SystemClock().now()),
                        stale_only=stale_only,
                    )
                if claimed is None:
                    continue
            except sqlite3.Error as error:
                details = capture_failure(error, conversion=True)
                _LOGGER.error(
                    "Pending artifact metadata cleanup failed; artifact_id=%s "
                    "error_category=%s exception_type=%s safe_stack_frames=%s",
                    artifact_id,
                    details.error_category,
                    details.exception_type,
                    details.stack_frames,
                )
                continue

            if owns_file:
                try:
                    unlink_artifact_file(
                        self.workspace,
                        project_id,
                        stored_rel_path,
                        expected_size_bytes=int(row["size_bytes"]),
                        expected_sha256=str(row["sha256"]),
                    )
                except (OSError, RuntimeError, ValueError) as error:
                    details = capture_failure(error, conversion=True)
                    _LOGGER.error(
                        "Pending artifact file cleanup failed; artifact_id=%s "
                        "error_category=%s exception_type=%s safe_stack_frames=%s",
                        artifact_id,
                        details.error_category,
                        details.exception_type,
                        details.stack_frames,
                    )
                    continue
            try:
                with self.database.unit_of_work() as connection:
                    self.repository.delete_cleaned_pending_artifact(
                        connection,
                        project_id=project_id,
                        job_id=job_id,
                        artifact_id=artifact_id,
                        fencing_token=fencing_token,
                    )
            except sqlite3.Error as error:
                details = capture_failure(error, conversion=True)
                _LOGGER.error(
                    "Pending artifact metadata cleanup failed; artifact_id=%s "
                    "error_category=%s exception_type=%s safe_stack_frames=%s",
                    artifact_id,
                    details.error_category,
                    details.exception_type,
                    details.stack_frames,
                )

    @staticmethod
    def _remove_owned_directory(path: Path) -> None:
        try:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
                try:
                    path.parent.rmdir()
                except OSError:
                    pass
        except OSError as error:
            details = capture_failure(error, conversion=True)
            _LOGGER.warning(
                "Temporary conversion directory cleanup failed; error_category=%s "
                "exception_type=%s safe_stack_frames=%s",
                details.error_category,
                details.exception_type,
                details.stack_frames,
            )

    @staticmethod
    def _duckdb_version() -> str:
        import duckdb

        return duckdb.__version__

    @staticmethod
    def _pyarrow_version() -> str:
        import pyarrow  # type: ignore[import-untyped]

        return str(pyarrow.__version__)

    @staticmethod
    def _intelligence_context(
        job: JobRecord,
        version_id: str,
        source: _StoredSource,
        schema: tuple[ColumnSchema, ...],
        row_count: int,
        profile: dict[str, Any],
    ) -> dict[str, Any]:
        profile_columns = {item["column_id"]: item for item in profile["columns"]}
        context_columns: list[dict[str, Any]] = []
        for column in schema:
            stats = profile_columns[column.column_id]
            null_percent = float(stats["null_percentage"]["value"])
            distinct_value = stats["distinct_count"]["value"]
            ratio = (
                int(distinct_value) / row_count
                if row_count and distinct_value is not None
                else None
            )
            context_columns.append(
                {
                    "column_ref": column.column_id,
                    "logical_type": column.logical_type,
                    "null_percentage": round(null_percent, 2),
                    "cardinality_class": (
                        "unknown"
                        if ratio is None
                        else "high"
                        if ratio > 0.8
                        else "medium"
                        if ratio > 0.2
                        else "low"
                    ),
                    "classification": "minimized_metadata",
                }
            )
        return {
            "context_schema_version": 1,
            "metadata_policy_version": 1,
            "project_id": job.project_id,
            "dataset_id": None,
            "dataset_version_id": version_id,
            "dimensions": {"rows": row_count, "columns": len(schema)},
            "columns": context_columns,
            "quality_summary": {
                "warning_codes": sorted(
                    {warning for item in profile["columns"] for warning in item["warnings"]}
                ),
                "duplicate_rows": "not_computed",
            },
            "lineage": {"source_id": source.source_id},
            "resource_constraints": {
                "row_level_data_available": False,
                "planner_may_request_local_tools": True,
            },
            "privacy": {
                "raw_values_included": False,
                "source_name_included": False,
                "filesystem_paths_included": False,
                "column_names_included": False,
                "provider_default": "local_only",
                "remote_provider_consent_required": True,
            },
        }

    def _published_for_job(self, project_id: str, job_id: str) -> DatasetVersion | None:
        try:
            with self.database.connection() as connection:
                return self.repository.version_for_job(connection, project_id, job_id)
        except sqlite3.Error:
            raise JobFailure("DATASET_LOOKUP_FAILED") from None

    @staticmethod
    def _job_result(version: DatasetVersion) -> dict[str, Any]:
        schema_fingerprint = sha256([column.model_dump(mode="json") for column in version.columns])
        return {
            "dataset_id": version.dataset_id,
            "dataset_version_id": version.id,
            "artifact_id": version.parquet_artifact_id,
            "row_count": version.row_count,
            "schema_fingerprint": schema_fingerprint,
        }
