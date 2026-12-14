from __future__ import annotations

import logging

from app.audit.service import AuditService
from app.config import Settings
from app.core.ids import new_ulid
from app.core.logging import configure_logging, safe_exception_hooks
from app.datasets.service import DatasetService
from app.deletion.service import DeletionService
from app.ingestion.resumable_service import UploadSessionService
from app.ingestion.service import SourceService
from app.jobs.diagnostics import capture_failure
from app.jobs.service import JobService
from app.jobs.worker import JobWorker
from app.storage.migrate import Migrator
from app.storage.sqlite import Database
from app.storage.workspace import Workspace


def run_worker(settings: Settings | None = None) -> None:
    with safe_exception_hooks():
        try:
            _run_worker(settings)
        except KeyboardInterrupt:
            raise SystemExit(130) from None
        except SystemExit as error:
            if error.code is None or type(error.code) is int:
                raise
            _log_safe_process_failure(error)
            raise SystemExit(1) from None
        except BaseException as error:
            _log_safe_process_failure(error)
            raise SystemExit(1) from None


def _log_safe_process_failure(error: BaseException) -> None:
    failure = capture_failure(error, conversion=False)
    logging.getLogger("xagenticdb.jobs").critical(
        "Worker process failed; error_category=%s exception_type=%s safe_stack_frames=%s",
        failure.error_category,
        failure.exception_type,
        failure.stack_frames,
    )


def _run_worker(settings: Settings | None = None) -> None:
    active_settings = settings or Settings()
    configure_logging()
    workspace = Workspace(active_settings.workspace_dir)
    workspace.ensure_layout()
    database = Database(workspace.database_path)
    Migrator(database).apply_all()
    job_service = JobService(database)
    audit_service = AuditService()
    source_service = SourceService(database, workspace, audit_service, active_settings)
    source_service.recover_interrupted()
    dataset_service = DatasetService(database, workspace, active_settings)
    deletion_service = DeletionService(database, workspace, audit_service)
    dataset_service.recover_pending_artifacts()
    upload_service = UploadSessionService(
        database, workspace, active_settings, source_service, job_service
    )
    upload_service.recover_expired()
    worker = JobWorker(
        job_service,
        {
            "source_conversion": dataset_service.handle_conversion,
            "source_upload": upload_service.handle_upload_job,
        },
        worker_id=f"worker-{new_ulid()}",
        lease_seconds=30,
        poll_seconds=0.5,
    )
    logging.getLogger("xagenticdb.jobs").info("Persistent single-slot worker started")

    def maintenance() -> None:
        dataset_service.recover_pending_artifacts()
        upload_service.recover_expired()
        deletion_service.process_pending()

    worker.run_forever(maintenance=maintenance)


def main() -> None:
    run_worker()


if __name__ == "__main__":
    main()
