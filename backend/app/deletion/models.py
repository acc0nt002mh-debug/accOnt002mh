from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DeletionState = Literal[
    "previewed", "protecting", "cleanup_pending", "cleanup_failed", "completed", "expired"
]
DeletionTargetType = Literal["dataset_version"]
DeletionOperationStage = Literal[
    "review", "protecting", "removing_records", "cleaning_files", "complete", "expired"
]
DeletionEventType = Literal[
    "deletion.previewed",
    "deletion.protecting",
    "deletion.records_removed",
    "deletion.cleanup_progress",
    "deletion.cleanup_failed",
    "deletion.completed",
    "deletion.expired",
]


class DeletionModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DatasetVersionDeletionPreviewIn(DeletionModel):
    dataset_id: str = Field(min_length=26, max_length=26)
    version_id: str = Field(min_length=26, max_length=26)


class DatasetVersionDeletionConfirmIn(DeletionModel):
    preview_id: str = Field(min_length=26, max_length=26)
    impact_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    explicit_confirmation: Literal[True]


class DatasetVersionDeletionImpact(DeletionModel):
    jobs: int = Field(ge=0)
    job_events: int = Field(ge=0)
    profiles: int = Field(ge=0)
    contexts: int = Field(ge=0)
    artifacts: int = Field(ge=0)
    owned_files: int = Field(ge=0)
    estimated_bytes: int = Field(ge=0)
    shared_artifacts_preserved: int = Field(ge=0)
    shared_files_preserved: int = Field(ge=0)


class DatasetVersionDeletionPreviewOut(DeletionModel):
    preview_id: str
    target_type: DeletionTargetType = "dataset_version"
    project_id: str
    dataset_id: str
    dataset_name: str
    version_id: str
    version_number: int
    impact_digest: str
    expires_at: str
    impact: DatasetVersionDeletionImpact


class DeletionOperationOut(DeletionModel):
    operation_id: str
    target_type: DeletionTargetType
    state: DeletionState
    stage: DeletionOperationStage
    impact: DatasetVersionDeletionImpact
    files_pending: int = Field(ge=0)
    files_cleaned: int = Field(ge=0)
    files_preserved: int = Field(ge=0)
    failure_code: str | None = None
    retry_count: int = Field(ge=0)
    last_event_id: int = Field(ge=0)
    status_url: str
    events_url: str


class DeletionEventOut(DeletionModel):
    event_id: int
    event_type: DeletionEventType
    state: DeletionState
    stage: str
    counts: dict[str, int]
    created_at: str


class DeletionEventBatch(DeletionModel):
    snapshot: DeletionOperationOut
    events: tuple[DeletionEventOut, ...]
