from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.datasets.models import LogicalType


class PlannerModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ContextDimensions(PlannerModel):
    rows: int = Field(ge=0)
    columns: int = Field(ge=0)


class ContextColumn(PlannerModel):
    column_ref: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    logical_type: LogicalType
    null_percentage: float = Field(ge=0, le=100)
    cardinality_class: Literal["low", "medium", "high", "unknown"]
    classification: Literal["minimized_metadata"]


class DatasetIntelligenceContext(PlannerModel):
    context_schema_version: Literal[1]
    metadata_policy_version: int = Field(ge=1)
    project_id: str
    dataset_id: str
    dataset_version_id: str
    dimensions: ContextDimensions
    columns: tuple[ContextColumn, ...]
    quality_summary: dict[str, object]
    lineage: dict[str, str]
    resource_constraints: dict[str, bool]
    privacy: dict[str, bool | str]


class AnalysisPlanRequest(PlannerModel):
    user_intent: str = Field(min_length=1, max_length=2000)


class ProposedTool(PlannerModel):
    tool_id: Literal[
        "duckdb.read_only_profile",
        "duckdb.read_only_aggregate",
        "duckdb.read_only_temporal_summary",
    ]
    availability: Literal["proposal_only_not_executed"]
    purpose: str


class ResourceEstimate(PlannerModel):
    memory_budget_bytes: int = Field(gt=0)
    full_dataset_scan_expected: bool
    bounded_output_rows: int = Field(ge=0)


class AnalysisPlanTask(PlannerModel):
    task_id: Literal["quality_review", "intent_summary", "temporal_summary"]
    title: str
    required_columns: tuple[str, ...]
    dependencies: tuple[str, ...]
    required_tools: tuple[ProposedTool, ...]
    estimated_resources: ResourceEstimate
    expected_outputs: tuple[str, ...]
    data_quality_prerequisites: tuple[str, ...]


class PlanPrivacy(PlannerModel):
    provider: Literal["deterministic_local"]
    raw_rows_included: Literal[False]
    raw_values_included: Literal[False]
    filesystem_paths_included: Literal[False]
    remote_provider_used: Literal[False]
    remote_consent_required_before_any_remote_use: Literal[True]


class AnalysisPlan(PlannerModel):
    plan_schema_version: Literal[1]
    project_id: str
    dataset_id: str
    dataset_version_id: str
    user_intent: str
    tasks: tuple[AnalysisPlanTask, ...]
    uncertainties: tuple[str, ...]
    safety_considerations: tuple[str, ...]
    privacy: PlanPrivacy
    execution_status: Literal["not_executed"]
    user_approval_required: Literal[True]
