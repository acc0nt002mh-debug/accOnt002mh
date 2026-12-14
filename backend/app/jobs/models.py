from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

JobKind = Literal["source_upload", "source_conversion", "source_profile"]
JobState = Literal[
    "queued",
    "running",
    "cancel_requested",
    "succeeded",
    "failed",
    "cancelled",
]
JobStage = Literal["queued", "validating", "converting", "verifying", "publishing", "profiling"]
JobPhase = Literal[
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
JobErrorCategory = Literal[
    "conversion",
    "input_format",
    "integrity",
    "resource_limit",
    "storage_io",
    "database",
    "worker_internal",
    "publication",
]
ProgressUnit = Literal["items", "bytes", "rows"]


class JobModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ConversionOptions(JobModel):
    schema_policy: Literal["raw_text_first"] = "raw_text_first"
    malformed_record_policy: Literal["fail"] = "fail"


class ConversionCreateIn(JobModel):
    dataset_id: str | None = Field(default=None, min_length=26, max_length=26)
    options: ConversionOptions = Field(default_factory=ConversionOptions)


class JobProgress(JobModel):
    stage: JobStage
    completed: int = Field(default=0, ge=0)
    total: int = Field(default=0, ge=0)
    unit: ProgressUnit = "items"


class JobRecord(JobModel):
    id: str
    project_id: str
    source_id: str
    kind: JobKind
    state: JobState
    payload: dict[str, Any]
    request_hash: str
    idempotency_expires_at: str | None
    progress: JobProgress
    phase: JobPhase | None = None
    failure_stage: JobPhase | None = None
    error_category: JobErrorCategory | None = None
    result: dict[str, Any] | None
    error_code: str | None
    attempt: int
    fencing_token: int
    lease_owner: str | None
    lease_expires_at: str | None
    heartbeat_at: str | None
    cancel_requested_at: str | None
    created_at: str
    updated_at: str
    started_at: str | None
    finished_at: str | None
    last_event_id: int


class JobEvent(JobModel):
    event_id: int
    event_type: str
    payload: dict[str, str | int | bool | None]
    created_at: str


class JobOut(JobModel):
    id: str
    project_id: str
    source_id: str
    dataset_id: str | None = None
    kind: JobKind
    state: JobState
    progress: JobProgress
    phase: JobPhase | None = None
    failure_stage: JobPhase | None = None
    error_category: JobErrorCategory | None = None
    result: dict[str, Any] | None
    error_code: str | None
    attempt: int
    created_at: str
    updated_at: str
    started_at: str | None
    finished_at: str | None
    last_event_id: int


class JobCreateResult(JobModel):
    job: JobRecord
    replay: bool


class JobEventBatch(JobModel):
    snapshot: JobOut | None
    events: tuple[JobEvent, ...]


class JobPage(JobModel):
    items: tuple[JobOut, ...]
    limit: int = Field(ge=1, le=100)
