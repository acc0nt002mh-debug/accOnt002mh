from __future__ import annotations

import sqlite3

from app.core.errors import DomainError
from app.core.sqlite_errors import raise_sqlite_error
from app.datasets.repository import DatasetRepository
from app.planner.models import (
    AnalysisPlan,
    AnalysisPlanRequest,
    AnalysisPlanTask,
    DatasetIntelligenceContext,
    PlanPrivacy,
    ProposedTool,
    ResourceEstimate,
)
from app.storage.sqlite import Database

_MEMORY_BUDGET_BYTES = 256 * 1024 * 1024
_OUTPUT_ROW_LIMIT = 1000


class PlannerService:
    """Propose deterministic plans without executing tools or calling a model."""

    def __init__(self, database: Database, repository: DatasetRepository | None = None) -> None:
        self.database = database
        self.repository = repository or DatasetRepository()

    def create_plan(
        self,
        project_id: str,
        dataset_id: str,
        version_id: str,
        request: AnalysisPlanRequest,
    ) -> AnalysisPlan:
        try:
            with self.database.unit_of_work(write=False) as connection:
                raw_context = self.repository.intelligence_context(
                    connection, project_id, dataset_id, version_id
                )
                if raw_context is None:
                    raise DomainError(
                        "DATASET_VERSION_NOT_FOUND",
                        "The requested Dataset Version was not found in this Project.",
                        status_code=404,
                    )
                context = DatasetIntelligenceContext.model_validate(raw_context)
                if (
                    context.project_id != project_id
                    or context.dataset_id != dataset_id
                    or context.dataset_version_id != version_id
                ):
                    raise DomainError(
                        "DATASET_VERSION_NOT_FOUND",
                        "The requested Dataset Version was not found in this Project.",
                        status_code=404,
                    )
        except sqlite3.Error as error:
            raise_sqlite_error(error)
        return self._propose(context, request)

    @staticmethod
    def _propose(context: DatasetIntelligenceContext, request: AnalysisPlanRequest) -> AnalysisPlan:
        intent = request.user_intent.strip()
        intent_terms = set(intent.casefold().split())
        wants_temporal = bool(intent_terms & {"trend", "trends", "time", "temporal", "over-time"})
        warning_codes = context.quality_summary.get("warning_codes", [])
        safe_warning_codes = (
            tuple(sorted(str(code) for code in warning_codes))
            if isinstance(warning_codes, list)
            else ()
        )
        temporal_refs = tuple(
            column.column_ref for column in context.columns if column.logical_type == "DATE"
        )
        measurable_refs = tuple(
            column.column_ref
            for column in context.columns
            if column.logical_type in {"BIGINT", "DOUBLE"}
        )
        quality_tool = ProposedTool(
            tool_id="duckdb.read_only_profile",
            availability="proposal_only_not_executed",
            purpose="Review the already computed, minimized profile summary locally.",
        )
        aggregate_tool = ProposedTool(
            tool_id="duckdb.read_only_aggregate",
            availability="proposal_only_not_executed",
            purpose=(
                "Compute bounded local aggregates only after a separate execution feature is "
                "approved."
            ),
        )
        tasks = [
            AnalysisPlanTask(
                task_id="quality_review",
                title="Review dataset quality prerequisites",
                required_columns=(),
                dependencies=(),
                required_tools=(quality_tool,),
                estimated_resources=ResourceEstimate(
                    memory_budget_bytes=_MEMORY_BUDGET_BYTES,
                    full_dataset_scan_expected=False,
                    bounded_output_rows=0,
                ),
                expected_outputs=("quality prerequisite summary",),
                data_quality_prerequisites=safe_warning_codes,
            )
        ]
        uncertainties: list[str] = []
        if wants_temporal:
            if temporal_refs:
                temporal_tool = ProposedTool(
                    tool_id="duckdb.read_only_temporal_summary",
                    availability="proposal_only_not_executed",
                    purpose="Summarize approved temporal metadata locally after user approval.",
                )
                tasks.append(
                    AnalysisPlanTask(
                        task_id="temporal_summary",
                        title="Propose a temporal summary",
                        required_columns=temporal_refs,
                        dependencies=("quality_review",),
                        required_tools=(temporal_tool,),
                        estimated_resources=ResourceEstimate(
                            memory_budget_bytes=_MEMORY_BUDGET_BYTES,
                            full_dataset_scan_expected=True,
                            bounded_output_rows=_OUTPUT_ROW_LIMIT,
                        ),
                        expected_outputs=("bounded temporal summary",),
                        data_quality_prerequisites=("confirm timestamp parsing and missingness",),
                    )
                )
            else:
                uncertainties.append(
                    "The minimized context exposes no DATE columns for a temporal summary."
                )
        else:
            tasks.append(
                AnalysisPlanTask(
                    task_id="intent_summary",
                    title="Propose a bounded intent summary",
                    required_columns=measurable_refs,
                    dependencies=("quality_review",),
                    required_tools=(aggregate_tool,),
                    estimated_resources=ResourceEstimate(
                        memory_budget_bytes=_MEMORY_BUDGET_BYTES,
                        full_dataset_scan_expected=True,
                        bounded_output_rows=_OUTPUT_ROW_LIMIT,
                    ),
                    expected_outputs=("bounded aggregate summary",),
                    data_quality_prerequisites=("review null percentages and type conflicts",),
                )
            )
            if not measurable_refs:
                uncertainties.append("No numeric columns are exposed in the minimized context.")
        if context.dimensions.rows == 0:
            uncertainties.append("The Dataset Version contains no rows.")
        return AnalysisPlan(
            plan_schema_version=1,
            project_id=context.project_id,
            dataset_id=context.dataset_id,
            dataset_version_id=context.dataset_version_id,
            user_intent=intent,
            tasks=tuple(tasks),
            uncertainties=tuple(uncertainties),
            safety_considerations=(
                "This proposal does not execute a query or change data.",
                "Only column references and minimized Dataset Intelligence Context are used.",
                "A future tool runner must enforce Project/Version authorization and output "
                "limits.",
            ),
            privacy=PlanPrivacy(
                provider="deterministic_local",
                raw_rows_included=False,
                raw_values_included=False,
                filesystem_paths_included=False,
                remote_provider_used=False,
                remote_consent_required_before_any_remote_use=True,
            ),
            execution_status="not_executed",
            user_approval_required=True,
        )
