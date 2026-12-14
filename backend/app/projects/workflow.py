from __future__ import annotations

import re
import sqlite3
from collections.abc import Mapping, Sequence
from typing import Protocol, cast

from app.core.canonical_json import loads
from app.projects.models import (
    ProjectCounts,
    WorkflowJobDetail,
    WorkflowJobErrorCategory,
    WorkflowJobPhase,
    WorkflowJobStage,
    WorkflowJobState,
    WorkflowJobUnit,
    WorkflowOut,
    WorkflowStage,
    WorkflowStageOut,
    WorkflowStageState,
)

_JOB_STATES = frozenset(
    {"queued", "running", "cancel_requested", "succeeded", "failed", "cancelled"}
)
_JOB_STAGES = frozenset(
    {"queued", "validating", "converting", "verifying", "publishing", "profiling"}
)
_JOB_PHASES = frozenset(
    {
        "source_loading",
        "source_integrity_check",
        "resource_preflight",
        "csv_sniffing",
        "raw_text_writing",
        "raw_identity_verification",
        "ndjson_text_staging",
        "schema_census",
        "typed_parquet_writing",
        "profiling",
        "parquet_validation",
        "raw_parquet_validation",
        "typed_parquet_validation",
        "source_revalidation",
        "artifact_hashing",
        "publication",
        "existing_parquet_validation",
    }
)
_JOB_ERROR_CATEGORIES = frozenset(
    {
        "conversion",
        "input_format",
        "integrity",
        "resource_limit",
        "storage_io",
        "database",
        "worker_internal",
        "publication",
    }
)
_JOB_ERROR_CODE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")


def workflow_job_detail(row: Mapping[str, object]) -> WorkflowJobDetail | None:
    """Build a deliberately small, allow-listed Job summary for the Workflow API."""
    job_id = row.get("id")
    state = row.get("state")
    if type(job_id) is not str or type(state) is not str or state not in _JOB_STATES:
        return None

    progress: object = {}
    failure: object = {}
    phase_payload: object = {}
    try:
        progress = loads(str(row.get("progress_json") or "{}"))
        failure = loads(str(row.get("failure_payload_json") or "{}"))
        phase_payload = loads(str(row.get("phase_payload_json") or "{}"))
    except (TypeError, ValueError):
        pass
    progress = progress if isinstance(progress, dict) else {}
    failure = failure if isinstance(failure, dict) else {}
    phase_payload = phase_payload if isinstance(phase_payload, dict) else {}

    stage = progress.get("stage")
    phase = phase_payload.get("phase")
    phase_event_type = row.get("phase_event_type")
    phase_state = phase_payload.get("state")
    failure_stage = failure.get("failure_stage")
    category = failure.get("error_category")
    unit = progress.get("unit")
    error_code = row.get("error_code")

    # A queued snapshot is authoritative. Never render a previously persisted phase
    # or counter as if a Worker were currently executing it.
    if state == "queued":
        stage = "queued"
        phase = None
        completed = total = 0
        unit = "items"
    else:
        completed = (
            progress.get("completed", 0)
            if type(progress.get("completed", 0)) is int and progress.get("completed", 0) >= 0
            else 0
        )
        total = (
            progress.get("total", 0)
            if type(progress.get("total", 0)) is int and progress.get("total", 0) >= 0
            else 0
        )
        if type(stage) is str and stage == "queued":
            stage = None
        # A phase is current only when the latest persisted progress event belongs
        # to the active attempt. A recovery marker ends the previous attempt's claim.
        if (
            state not in {"running", "cancel_requested"}
            or phase_event_type != "job.progress"
            or type(phase_state) is not str
            or phase_state not in {"running", "cancel_requested"}
            or phase_payload.get("stage") != progress.get("stage")
        ):
            phase = None
        if phase_event_type == "job.recovered" and state in {"running", "cancel_requested"}:
            # The recovery marker starts a new attempt but does not establish that
            # the previous attempt's stage or counters are still current.
            stage = None
            phase = None
            completed = total = 0
            unit = "items"

    return WorkflowJobDetail(
        job_id=job_id,
        state=cast(WorkflowJobState, state),
        stage=cast(
            WorkflowJobStage | None,
            stage if type(stage) is str and stage in _JOB_STAGES else None,
        ),
        phase=cast(
            WorkflowJobPhase | None,
            phase if type(phase) is str and phase in _JOB_PHASES else None,
        ),
        completed=completed,
        total=total,
        unit=cast(
            WorkflowJobUnit,
            unit if type(unit) is str and unit in {"items", "bytes", "rows"} else "items",
        ),
        failure_stage=(
            cast(WorkflowJobPhase, failure_stage)
            if state == "failed" and type(failure_stage) is str and failure_stage in _JOB_PHASES
            else None
        ),
        error_category=(
            cast(WorkflowJobErrorCategory, category)
            if state == "failed" and type(category) is str and category in _JOB_ERROR_CATEGORIES
            else None
        ),
        error_code=(
            error_code
            if state == "failed"
            and type(error_code) is str
            and _JOB_ERROR_CODE.fullmatch(error_code)
            else None
        ),
        recovered=phase_event_type == "job.recovered",
    )


WORKFLOW_SOURCE_DETAILS_LIMIT = 100

WORKFLOW_STAGES: tuple[WorkflowStage, ...] = (
    "intake",
    "canonical",
    "explore",
    "profile",
    "quality",
    "cleaning_proposal",
)


class ProjectCountsProvider(Protocol):
    def counts_for_project(
        self, project_id: str, connection: sqlite3.Connection | None = None
    ) -> ProjectCounts: ...


class ActiveWorkProvider(Protocol):
    def has_active_work(self, connection: sqlite3.Connection, project_id: str) -> bool: ...


class StageStatusProvider(Protocol):
    def stage_status(self, project_id: str) -> Mapping[WorkflowStage, WorkflowStageState]: ...


class ZeroProjectCountsProvider:
    def counts_for_project(
        self, project_id: str, connection: sqlite3.Connection | None = None
    ) -> ProjectCounts:
        del project_id, connection
        return ProjectCounts()


class NoActiveWorkProvider:
    def has_active_work(self, connection: sqlite3.Connection, project_id: str) -> bool:
        del connection, project_id
        return False


class WorkflowAggregator:
    def __init__(self, providers: Sequence[StageStatusProvider] = ()) -> None:
        self.providers = tuple(providers)

    def build(self, project_id: str) -> WorkflowOut:
        updates: dict[WorkflowStage, WorkflowStageState] = {}
        datasets = ()
        next_action = None
        for provider in self.providers:
            for stage, state in provider.stage_status(project_id).items():
                if stage not in WORKFLOW_STAGES:
                    raise ValueError("Workflow provider returned an unsupported stage.")
                updates[stage] = state
            project_view = getattr(provider, "project_view", None)
            if callable(project_view):
                datasets, next_action = project_view(project_id)
        stages = tuple(
            WorkflowStageOut(
                stage=stage,
                status=updates[stage].status if stage in updates else "not_started",
                detail_counts=(updates[stage].detail_counts if stage in updates else {}),
                reason_counts=(updates[stage].reason_counts if stage in updates else ()),
                source_details=(updates[stage].source_details if stage in updates else ()),
                source_details_truncated=(
                    updates[stage].source_details_truncated if stage in updates else False
                ),
                next_action=updates[stage].next_action if stage in updates else None,
            )
            for stage in WORKFLOW_STAGES
        )
        # `next_stage` is retained for response compatibility. New consumers should
        # use the Dataset/Version-aware structured `next_action` below.
        next_stage = next(
            (stage.stage for stage in stages if stage.status != "done"),
            None,
        )
        return WorkflowOut(
            stages=stages,
            next_stage=next_stage,
            datasets=datasets,
            next_action=next_action,
        )
