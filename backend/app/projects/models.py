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


class WorkflowStageOut(ProjectModel):
    stage: WorkflowStage
    status: WorkflowStatus
    detail_counts: dict[str, int] = Field(default_factory=dict)
    next_action: WorkflowNextAction | None = None


class WorkflowOut(ProjectModel):
    stages: tuple[WorkflowStageOut, ...]
    next_stage: WorkflowStage | None


class WorkflowStageState(ProjectModel):
    status: WorkflowStatus
    detail_counts: dict[str, int] = Field(default_factory=dict)
    next_action: WorkflowNextAction | None = None
