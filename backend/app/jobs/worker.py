from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.jobs.diagnostics import SafeFailureDetails, capture_failure, safe_phase
from app.jobs.models import JobErrorCategory, JobKind, JobPhase, JobProgress, JobRecord
from app.jobs.service import JobService

_LOGGER = logging.getLogger("xagenticdb.jobs")


def _log_safe_exception(message: str, error: BaseException) -> None:
    failure = capture_failure(error, conversion=False)
    _LOGGER.error(
        "%s; error_category=%s exception_type=%s safe_stack_frames=%s",
        message,
        failure.error_category,
        failure.exception_type,
        failure.stack_frames,
    )


class JobCancelled(Exception):
    """Raised at a cooperative checkpoint after cancellation was requested."""


class JobLeaseLost(Exception):
    """Raised when another worker has fenced this attempt."""


class JobFailure(Exception):
    def __init__(
        self,
        code: str,
        *,
        failure_stage: JobPhase | None = None,
        details: SafeFailureDetails | None = None,
    ) -> None:
        valid_code = (
            type(code) is str
            and 1 <= len(code) <= 64
            and "A" <= code[0] <= "Z"
            and all(
                character == "_" or "A" <= character <= "Z" or "0" <= character <= "9"
                for character in code[1:]
            )
        )
        if not valid_code:
            raise ValueError("Job error code is invalid.")
        super().__init__(code)
        self.code = code
        self.failure_stage = failure_stage
        self.details = details

    @classmethod
    def from_exception(
        cls,
        code: str,
        error: Exception,
        *,
        failure_stage: JobPhase | None,
        conversion: bool = True,
    ) -> JobFailure:
        return cls(
            code,
            failure_stage=failure_stage,
            details=capture_failure(error, conversion=conversion),
        )

    @property
    def error_category(self) -> JobErrorCategory | None:
        if self.details is not None:
            return self.details.error_category
        if self.code in {"INSUFFICIENT_DISK_SPACE", "SOURCE_TOO_LARGE"}:
            return "resource_limit"
        if self.code in {"STORAGE_UNAVAILABLE", "SOURCE_ARTIFACT_UNAVAILABLE"}:
            return "storage_io"
        if self.code in {"SOURCE_INTEGRITY_MISMATCH", "SOURCE_INTEGRITY_METADATA_MISSING"}:
            return "integrity"
        if self.code == "SOURCE_FORMAT_UNSUPPORTED":
            return "input_format"
        if self.code in {"ARTIFACT_REGISTRATION_FAILED", "PARQUET_SCHEMA_UNSUPPORTED"}:
            return "publication"
        return None


@dataclass(slots=True)
class JobExecutionContext:
    service: JobService
    job: JobRecord
    worker_id: str
    lease_seconds: int
    cancel_requested: threading.Event
    lease_lost: threading.Event
    phase: JobPhase | None = None

    def report_phase(self, phase: str) -> None:
        safe = safe_phase(phase)
        if safe is None:
            raise ValueError("Job phase is not in the diagnostic allowlist.")
        if not self.service.report_phase(
            self.job.id,
            self.worker_id,
            self.job.fencing_token,
            safe,
            lease_seconds=self.lease_seconds,
        ):
            raise JobLeaseLost
        self.phase = safe
        _LOGGER.info("Job phase changed; job_id=%s phase=%s", self.job.id, safe)

    def checkpoint(self) -> None:
        if self.lease_lost.is_set():
            raise JobLeaseLost
        if self.cancel_requested.is_set():
            raise JobCancelled
        if self.service.is_cancel_requested(self.job.id, self.job.fencing_token):
            raise JobCancelled
        if not self.service.heartbeat(
            self.job.id,
            self.worker_id,
            self.job.fencing_token,
            lease_seconds=self.lease_seconds,
        ):
            raise JobLeaseLost

    def report(self, progress: JobProgress) -> None:
        if self.lease_lost.is_set():
            raise JobLeaseLost
        if self.cancel_requested.is_set():
            raise JobCancelled
        if self.service.is_cancel_requested(self.job.id, self.job.fencing_token):
            raise JobCancelled
        if not self.service.report_progress(
            self.job.id,
            self.worker_id,
            self.job.fencing_token,
            progress,
            lease_seconds=self.lease_seconds,
        ):
            raise JobLeaseLost


JobHandler = Callable[[JobRecord, JobExecutionContext], dict[str, Any]]


class JobWorker:
    """Single-slot durable worker; run in a supervised process, never a request task."""

    def __init__(
        self,
        service: JobService,
        handlers: dict[JobKind, JobHandler],
        *,
        worker_id: str,
        lease_seconds: int = 30,
        poll_seconds: float = 0.5,
    ) -> None:
        if lease_seconds < 2 or poll_seconds <= 0:
            raise ValueError("Worker lease and poll intervals are invalid.")
        self.service = service
        self.handlers = handlers
        self.worker_id = worker_id
        self.lease_seconds = lease_seconds
        self.poll_seconds = poll_seconds

    def run_once(self) -> bool:
        job = self.service.claim_next(self.worker_id, lease_seconds=self.lease_seconds)
        if job is None:
            return False
        _LOGGER.info(
            "Job claimed; job_id=%s kind=%s attempt=%s fencing_token=%s",
            job.id,
            job.kind,
            job.attempt,
            job.fencing_token,
        )
        if job.state == "cancel_requested":
            self.service.finish_cancelled(job.id, self.worker_id, job.fencing_token)
            return True
        handler = self.handlers.get(job.kind)
        if handler is None:
            self.service.fail(job.id, self.worker_id, job.fencing_token, "JOB_HANDLER_UNAVAILABLE")
            return True

        context = JobExecutionContext(
            service=self.service,
            job=job,
            worker_id=self.worker_id,
            lease_seconds=self.lease_seconds,
            cancel_requested=threading.Event(),
            lease_lost=threading.Event(),
        )
        heartbeat_stop = threading.Event()

        def heartbeat() -> None:
            interval = max(0.5, self.lease_seconds / 3)
            while not heartbeat_stop.wait(interval):
                if not self.service.heartbeat(
                    job.id,
                    self.worker_id,
                    job.fencing_token,
                    lease_seconds=self.lease_seconds,
                ):
                    context.lease_lost.set()
                    return
                if self.service.is_cancel_requested(job.id, job.fencing_token):
                    context.cancel_requested.set()
                    return

        heartbeat_thread = threading.Thread(
            target=heartbeat,
            name=f"job-heartbeat-{job.id}",
            daemon=True,
        )
        heartbeat_thread.start()
        try:
            result = handler(job, context)
        except JobCancelled:
            _LOGGER.info("Job cancelled; job_id=%s phase=%s", job.id, context.phase)
            self.service.finish_cancelled(job.id, self.worker_id, job.fencing_token)
        except JobLeaseLost:
            # A new fencing generation owns recovery; this attempt must not publish.
            _LOGGER.warning("Job lease lost; job_id=%s phase=%s", job.id, context.phase)
            return True
        except JobFailure as failure:
            failure_stage = failure.failure_stage or context.phase
            self._log_failure(
                job.id,
                failure.code,
                failure_stage,
                failure.details,
                failure.error_category,
            )
            if self.service.is_cancel_requested(job.id, job.fencing_token):
                self.service.finish_cancelled(job.id, self.worker_id, job.fencing_token)
            else:
                self.service.fail(
                    job.id,
                    self.worker_id,
                    job.fencing_token,
                    failure.code,
                    failure_stage=failure_stage,
                    error_category=failure.error_category,
                )
        except Exception as error:
            details = capture_failure(error, conversion=job.kind == "source_conversion")
            self._log_failure(job.id, "INTERNAL_ERROR", context.phase, details)
            self.service.fail(
                job.id,
                self.worker_id,
                job.fencing_token,
                "INTERNAL_ERROR",
                failure_stage=context.phase,
                error_category=details.error_category,
            )
        else:
            # A successful return means the handler crossed its last safe
            # cancellation checkpoint. Durable publication wins a racing
            # cancellation request so completed artifacts are not reported as
            # cancelled.
            self.service.complete(job.id, self.worker_id, job.fencing_token, result)
            _LOGGER.info("Job completed; job_id=%s", job.id)
        finally:
            heartbeat_stop.set()
            heartbeat_thread.join(timeout=2)
        return True

    @staticmethod
    def _log_failure(
        job_id: str,
        error_code: str,
        failure_stage: JobPhase | None,
        details: SafeFailureDetails | None,
        error_category: JobErrorCategory | None = None,
    ) -> None:
        if details is None:
            _LOGGER.error(
                "Job failed; job_id=%s error_code=%s failure_stage=%s "
                "error_category=%s diagnostics=unavailable",
                job_id,
                error_code,
                failure_stage or "unknown",
                error_category or "unknown",
            )
            return
        _LOGGER.error(
            "Job failed; job_id=%s error_code=%s failure_stage=%s error_category=%s "
            "exception_type=%s safe_stack_frames=%s",
            job_id,
            error_code,
            failure_stage or "unknown",
            details.error_category,
            details.exception_type,
            details.stack_frames,
        )

    def run_forever(
        self,
        stop: threading.Event | None = None,
        *,
        maintenance: Callable[[], None] | None = None,
        maintenance_interval: float = 60.0,
    ) -> None:
        if maintenance_interval <= 0:
            raise ValueError("Maintenance interval must be positive.")
        stopper = stop or threading.Event()
        next_maintenance = 0.0
        while not stopper.is_set():
            now = time.monotonic()
            if maintenance is not None and now >= next_maintenance:
                try:
                    maintenance()
                except Exception as error:
                    _log_safe_exception("Job worker maintenance failed", error)
                next_maintenance = time.monotonic() + maintenance_interval
            try:
                did_work = self.run_once()
            except KeyboardInterrupt:
                raise
            except SystemExit as error:
                if error.code is None or type(error.code) is int:
                    raise
                _log_safe_exception("Job worker stopped with a nonnumeric exit", error)
                raise SystemExit(1) from None
            except Exception as error:
                _log_safe_exception("Job worker iteration failed", error)
                # The previous behavior was fail-fast: this worker process exits and
                # its supervisor can recover any leased Job.
                raise SystemExit(1) from None
            if not did_work:
                time.sleep(self.poll_seconds)
