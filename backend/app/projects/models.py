from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ProjectStatus = Literal["active", "archived"]
ProjectSortKey = Literal["created_at", "name", "updated_at"]
SortDirection = Literal["asc", "desc"]
WorkflowStage = Literal[
    "intake",
    "canonical",
    "explore",
    "profile",
    "quality",
    "cleaning_proposal",
]
WorkflowStatus = Literal["not_started", "running", "needs_attention", "done", "stale"]
WorkflowIntakeStatus = Literal["receiving", "stored", "failed"]
WorkflowIntegrityStatus = Literal["unverified", "verified", "mismatch"]
WorkflowJobState = Literal[
    "queued", "running", "cancel_requested", "succeeded", "failed", "cancelled"
]
WorkflowJobStage = Literal[
    "queued", "validating", "converting", "verifying", "publishing", "profiling"
]
WorkflowJobPhase = Literal[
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
]
WorkflowJobErrorCategory = Literal[
    "conversion",
    "input_format",
    "integrity",
    "resource_limit",
    "storage_io",
    "database",
    "worker_internal",
    "publication",
]
WorkflowJobUnit = Literal["items", "bytes", "rows"]
WorkflowJobErrorCode = str
VersionWorkflowStage = Literal[
    "canonical",
    "baseline_profile",
    "extended_profile",
    "explore",
    "quality",
    "cleaning_proposal",
    "plan",
]
WorkflowNodeState = Literal[
    "unavailable", "blocked", "ready", "running", "done", "failed", "cancelled"
]
WorkflowNodeReason = Literal[
    "canonical_valid",
    "integrity_mismatch",
    "publication_metadata_invalid",
    "baseline_profile_valid",
    "baseline_profile_missing",
    "baseline_profile_invalid",
    "canonical_required",
    "profile_run_unavailable",
    "explore_unavailable",
    "quality_unavailable",
    "cleaning_proposal_unavailable",
    "plan_unavailable",
    "intake_failed",
    "intake_cancelled",
    "intake_in_progress",
    "conversion_failed",
    "conversion_cancelled",
    "conversion_in_progress",
    "publication_invalid",
    "source_without_version",
    "no_source",
    "no_dataset",
]
WorkflowReadActionKind = Literal[
    "open_sources", "open_datasets", "open_dataset_version", "choose_dataset_for_conversion"
]
WorkflowProjectNextActionKind = Literal[
    "attention_required",
    "wait_for_job",
    "add_source",
    "create_dataset",
    "choose_dataset_for_conversion",
    "capability_unavailable",
    "open_dataset_version",
]
WorkflowReasonCode = Literal[
    "intake_in_progress",
    "intake_failed",
    "intake_cancelled",
    "integrity_mismatch",
    "awaiting_upload",
    "canonical_not_started",
    "source_not_stored",
    "conversion_in_progress",
    "conversion_failed",
    "conversion_cancelled",
    "conversion_result_missing",
    "publication_metadata_invalid",
]


class ProjectModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ProjectCounts(ProjectModel):
    sources: int = Field(default=0, ge=0)
    datasets: int = Field(default=0, ge=0)
    valid_versions: int = Field(default=0, ge=0)


class ProjectCreate(ProjectModel):
    name: str
    description: str | None = Field(default=None, max_length=2000)


class ProjectPatch(ProjectModel):
    name: str | None = None
    description: str | None = Field(default=None, max_length=2000)
    status: ProjectStatus | None = None


class ProjectOut(ProjectModel):
    id: str
    name: str
    description: str | None
    status: ProjectStatus
    created_at: str
    updated_at: str
    counts: ProjectCounts


class ProjectSort(ProjectModel):
    field: ProjectSortKey
    direction: SortDirection


class ProjectListQuery(ProjectModel):
    status: ProjectStatus = "active"
    sort: tuple[ProjectSort, ...] = ()
    limit: int = Field(default=50, ge=1, le=200)
    cursor: str | None = None


class ProjectPage(ProjectModel):
    items: tuple[ProjectOut, ...]
    next_cursor: str | None
    limit: int


class WorkflowNextAction(ProjectModel):
    label: str
    route: str


class WorkflowJobDetail(ProjectModel):
    job_id: str
    state: WorkflowJobState
    stage: WorkflowJobStage | None = None
    phase: WorkflowJobPhase | None = None
    completed: int = Field(default=0, ge=0)
    total: int = Field(default=0, ge=0)
    unit: WorkflowJobUnit = "items"
    failure_stage: WorkflowJobPhase | None = None
    error_category: WorkflowJobErrorCategory | None = None
    error_code: WorkflowJobErrorCode | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]{0,63}$")
    recovered: bool = False


class WorkflowVersionDetail(ProjectModel):
    dataset_id: str
    version_id: str
    version_number: int = Field(ge=1)
    row_count: int = Field(ge=0)
    column_count: int = Field(ge=0)


class WorkflowSourceDetail(ProjectModel):
    source_id: str
    filename: str
    intake_status: WorkflowIntakeStatus
    integrity_status: WorkflowIntegrityStatus
    duplicate_content: bool = False
    canonical_status: WorkflowStatus | None = None
    latest_valid_version: WorkflowVersionDetail | None = None
    upload_job: WorkflowJobDetail | None = None
    conversion_job: WorkflowJobDetail | None = None
    reason_codes: tuple[WorkflowReasonCode, ...] = ()
    next_action: WorkflowNextAction | None = None


class WorkflowReasonCount(ProjectModel):
    code: WorkflowReasonCode
    count: int = Field(ge=0)


class WorkflowStageOut(ProjectModel):
    stage: WorkflowStage
    status: WorkflowStatus
    detail_counts: dict[str, int] = Field(default_factory=dict)
    reason_counts: tuple[WorkflowReasonCount, ...] = ()
    source_details: tuple[WorkflowSourceDetail, ...] = ()
    source_details_truncated: bool = False
    next_action: WorkflowNextAction | None = None


class WorkflowActionRef(ProjectModel):
    kind: WorkflowReadActionKind
    route: str


class WorkflowNodeOut(ProjectModel):
    stage: VersionWorkflowStage
    scope: Literal["version"] = "version"
    state: WorkflowNodeState
    reason_code: WorkflowNodeReason | None = None
    depends_on: tuple[VersionWorkflowStage, ...] = ()
    action: WorkflowActionRef | None = None
    evidence_refs: tuple[
        Literal["dataset_version", "conversion_job", "published_artifact", "baseline_profile"], ...
    ] = ()
    optional: bool = False


class WorkflowReadNextAction(ProjectModel):
    kind: WorkflowProjectNextActionKind
    dataset_id: str | None = None
    version_id: str | None = None
    source_id: str | None = None
    job_id: str | None = None
    stage: VersionWorkflowStage | WorkflowStage | None = None
    reason_code: WorkflowNodeReason | WorkflowReasonCode | None = None
    action: WorkflowActionRef | None = None


class DatasetVersionWorkflowOut(ProjectModel):
    project_id: str
    dataset_id: str
    version_id: str
    version_number: int = Field(ge=1)
    nodes: tuple[WorkflowNodeOut, ...]
    next_action: WorkflowReadNextAction | None


class WorkflowVersionSummary(ProjectModel):
    version_id: str
    version_number: int = Field(ge=1)
    row_count: int = Field(ge=0)
    created_at: str


class WorkflowDatasetOperation(ProjectModel):
    job_id: str
    source_id: str
    state: WorkflowJobState
    stage: WorkflowJobStage | None = None
    phase: WorkflowJobPhase | None = None
    recovered: bool = False


class WorkflowDatasetSummary(ProjectModel):
    dataset_id: str
    name: str
    version_count: int = Field(ge=0)
    latest_valid_version: WorkflowVersionSummary | None = None
    latest_valid_nodes: tuple[WorkflowNodeOut, ...] = ()
    last_activity: str
    attention_state: Literal["none", "needs_attention"] = "none"
    attention_version_id: str | None = None
    attention_stage: VersionWorkflowStage | None = None
    attention_reason_code: WorkflowNodeReason | None = None
    latest_operation: WorkflowDatasetOperation | None = None


class WorkflowOut(ProjectModel):
    stages: tuple[WorkflowStageOut, ...]
    next_stage: WorkflowStage | None
    datasets: tuple[WorkflowDatasetSummary, ...] = ()
    next_action: WorkflowReadNextAction | None = None


class WorkflowStageState(ProjectModel):
    status: WorkflowStatus
    detail_counts: dict[str, int] = Field(default_factory=dict)
    reason_counts: tuple[WorkflowReasonCount, ...] = ()
    source_details: tuple[WorkflowSourceDetail, ...] = ()
    source_details_truncated: bool = False
    next_action: WorkflowNextAction | None = None
