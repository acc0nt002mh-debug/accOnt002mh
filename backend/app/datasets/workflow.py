from __future__ import annotations

import re
import sqlite3
from collections import Counter
from collections.abc import Mapping
from contextlib import AbstractContextManager
from pathlib import PurePosixPath
from typing import Protocol, cast

from pydantic import ValidationError

from app.core.canonical_json import loads, sha256
from app.core.errors import DomainError
from app.core.sqlite_errors import raise_sqlite_error
from app.datasets.models import ColumnSchema
from app.datasets.repository import DatasetRepository
from app.projects.models import (
    DatasetVersionWorkflowOut,
    VersionWorkflowStage,
    WorkflowActionRef,
    WorkflowDatasetOperation,
    WorkflowDatasetSummary,
    WorkflowIntakeStatus,
    WorkflowIntegrityStatus,
    WorkflowNextAction,
    WorkflowNodeOut,
    WorkflowNodeReason,
    WorkflowNodeState,
    WorkflowReadNextAction,
    WorkflowReasonCode,
    WorkflowReasonCount,
    WorkflowSourceDetail,
    WorkflowStage,
    WorkflowStageState,
    WorkflowStatus,
    WorkflowVersionDetail,
    WorkflowVersionSummary,
)
from app.projects.workflow import (
    WORKFLOW_SOURCE_DETAILS_LIMIT,
    workflow_job_detail,
)

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_ACTIVE_JOB_STATES = frozenset({"queued", "running", "cancel_requested"})


class _ReadDatabase(Protocol):
    def unit_of_work(self, *, write: bool = True) -> AbstractContextManager[sqlite3.Connection]: ...


class CanonicalDataWorkflowProvider:
    """Derive Canonical Data readiness from persisted publication evidence only.

    Artifact validation here is metadata-level. It deliberately does not open or hash
    workspace files; the conversion Job's successful terminal state records that the
    conversion service completed its full validation before atomic publication.
    """

    def __init__(
        self,
        database: _ReadDatabase,
        repository: DatasetRepository | None = None,
    ) -> None:
        self.database = database
        self.repository = repository or DatasetRepository()

    @classmethod
    def count_valid_versions(
        cls,
        connection: sqlite3.Connection,
        project_id: str,
        repository: DatasetRepository | None = None,
    ) -> int:
        """Count Versions using the same metadata predicate as Canonical Data workflow."""
        repo = repository or DatasetRepository()
        sources = repo.workflow_sources(connection, project_id)
        sources_by_id = {str(row["id"]): row for row in sources}
        versions = repo.workflow_versions(connection, project_id)
        return sum(
            cls._is_valid_version(version, project_id, sources_by_id.get(str(version["source_id"])))
            for version in versions
        )

    def version_workflow(
        self, project_id: str, dataset_id: str, version_id: str
    ) -> DatasetVersionWorkflowOut:
        """Return the read-only workflow for one exact Project/Dataset/Version triple."""
        try:
            with self.database.unit_of_work(write=False) as connection:
                versions = self.repository.workflow_versions(
                    connection,
                    project_id,
                    dataset_id=dataset_id,
                    version_id=version_id,
                )
                if not versions:
                    raise self._version_not_found()
                row = versions[0]
                source_rows = self.repository.workflow_sources(
                    connection, project_id, str(row["source_id"])
                )
                profiles = self.repository.workflow_profiles(connection, project_id, (version_id,))
        except sqlite3.Error as error:
            raise_sqlite_error(error)
        source = source_rows[0] if source_rows else None
        profile = next(
            (item for item in profiles if item["dataset_version_id"] == version_id), None
        )
        return self._version_workflow(row, source, profile, project_id)

    def project_view(
        self, project_id: str
    ) -> tuple[tuple[WorkflowDatasetSummary, ...], WorkflowReadNextAction | None]:
        """Build the Dataset-aware Project view from persisted, Project-scoped evidence."""
        try:
            with self.database.unit_of_work(write=False) as connection:
                datasets = self.repository.workflow_datasets(connection, project_id)
                sources = self.repository.workflow_sources(connection, project_id)
                versions = self.repository.workflow_versions(connection, project_id)
                jobs = self.repository.workflow_project_jobs(connection, project_id)
                profiles = self.repository.workflow_profiles(connection, project_id)
        except sqlite3.Error as error:
            raise_sqlite_error(error)

        sources_by_id = {str(row["id"]): row for row in sources}
        profiles_by_version = {str(row["dataset_version_id"]): row for row in profiles}
        versions_by_dataset: dict[str, list[sqlite3.Row]] = {}
        valid_by_dataset: dict[str, list[sqlite3.Row]] = {}
        valid_source_ids: set[str] = set()
        for row in versions:
            dataset_id = str(row["dataset_id"])
            source = sources_by_id.get(str(row["source_id"]))
            versions_by_dataset.setdefault(dataset_id, []).append(row)
            if self._is_valid_version(row, project_id, source):
                valid_by_dataset.setdefault(dataset_id, []).append(row)
                valid_source_ids.add(str(row["source_id"]))

        latest_conversion_by_dataset: dict[str, sqlite3.Row] = {}
        latest_job_by_source_kind: dict[tuple[str, str], sqlite3.Row] = {}
        for job in jobs:
            kind = str(job["kind"])
            source_id = str(job["source_id"])
            latest_job_by_source_kind.setdefault((source_id, kind), job)
            dataset_id = job["dataset_id"]
            if kind == "source_conversion" and type(dataset_id) is str:
                latest_conversion_by_dataset.setdefault(dataset_id, job)

        summaries: list[WorkflowDatasetSummary] = []
        attention_candidates: list[tuple[str, WorkflowReadNextAction]] = []
        for dataset in datasets:
            dataset_id = str(dataset["id"])
            dataset_versions = versions_by_dataset.get(dataset_id, [])
            valid_versions = valid_by_dataset.get(dataset_id, [])
            valid_versions.sort(
                key=lambda row: (
                    int(row["version_number"]),
                    str(row["created_at"]),
                    str(row["id"]),
                ),
                reverse=True,
            )
            latest_row = valid_versions[0] if valid_versions else None
            latest_job = latest_conversion_by_dataset.get(dataset_id)
            activity = [str(dataset["created_at"])]
            activity.extend(str(row["created_at"]) for row in dataset_versions)
            if latest_job is not None:
                activity.append(str(latest_job["updated_at"]))
            last_activity = max(activity)

            latest_summary: WorkflowVersionSummary | None = None
            latest_nodes: tuple[WorkflowNodeOut, ...] = ()
            if latest_row is not None:
                latest_summary = WorkflowVersionSummary(
                    version_id=str(latest_row["id"]),
                    version_number=int(latest_row["version_number"]),
                    row_count=int(latest_row["row_count"]),
                    created_at=str(latest_row["created_at"]),
                )
                latest_nodes = self._version_workflow(
                    latest_row,
                    sources_by_id.get(str(latest_row["source_id"])),
                    profiles_by_version.get(str(latest_row["id"])),
                    project_id,
                ).nodes

            attention_version_id: str | None = None
            attention_stage: VersionWorkflowStage | None = None
            attention_reason: WorkflowNodeReason | None = None
            for invalid in dataset_versions:
                source = sources_by_id.get(str(invalid["source_id"]))
                if self._is_valid_version(invalid, project_id, source):
                    profile_state = self._profile_state(
                        invalid, profiles_by_version.get(str(invalid["id"]))
                    )
                    if profile_state[0] != "failed":
                        continue
                    attention_reason_for_version = profile_state[1]
                    attention_stage_for_version: VersionWorkflowStage = "baseline_profile"
                else:
                    attention_reason_for_version = (
                        "integrity_mismatch"
                        if source is not None and source["integrity_status"] == "mismatch"
                        else "publication_metadata_invalid"
                    )
                    attention_stage_for_version = "canonical"
                attention_version_id = str(invalid["id"])
                attention_stage = attention_stage_for_version
                attention_reason = attention_reason_for_version
                attention_candidates.append(
                    (
                        str(invalid["created_at"]),
                        WorkflowReadNextAction(
                            kind="attention_required",
                            dataset_id=dataset_id,
                            version_id=attention_version_id,
                            stage=attention_stage_for_version,
                            reason_code=attention_reason_for_version,
                        ),
                    )
                )
                break

            operation: WorkflowDatasetOperation | None = None
            if latest_job is not None:
                job_detail = workflow_job_detail(dict(latest_job))
                if job_detail is not None:
                    operation = WorkflowDatasetOperation(
                        job_id=job_detail.job_id,
                        source_id=str(latest_job["source_id"]),
                        state=job_detail.state,
                        stage=job_detail.stage,
                        phase=job_detail.phase,
                        recovered=job_detail.recovered,
                    )
                    if job_detail.state == "failed":
                        attention_version_id = None
                        attention_stage = "canonical"
                        attention_reason = "conversion_failed"
                        attention_candidates.append(
                            (
                                str(latest_job["updated_at"]),
                                WorkflowReadNextAction(
                                    kind="attention_required",
                                    dataset_id=dataset_id,
                                    source_id=operation.source_id,
                                    job_id=operation.job_id,
                                    stage="canonical",
                                    reason_code="conversion_failed",
                                ),
                            )
                        )

            version_source_mismatch = any(
                sources_by_id.get(str(row["source_id"])) is not None
                and sources_by_id[str(row["source_id"])]["integrity_status"] == "mismatch"
                for row in dataset_versions
            )
            dataset_attention = bool(attention_reason is not None or version_source_mismatch)
            summaries.append(
                WorkflowDatasetSummary(
                    dataset_id=dataset_id,
                    name=str(dataset["name"]),
                    version_count=int(dataset["version_count"]),
                    latest_valid_version=latest_summary,
                    latest_valid_nodes=latest_nodes,
                    last_activity=last_activity,
                    attention_state="needs_attention" if dataset_attention else "none",
                    attention_version_id=attention_version_id,
                    attention_stage=attention_stage,
                    attention_reason_code=attention_reason,
                    latest_operation=operation,
                )
            )

        # Source integrity mismatches and failed intake remain visible even before a
        # Dataset/Version exists. A cancelled intake is not misreported as failed.
        for source_id, source in sources_by_id.items():
            integrity_mismatch = source["integrity_status"] == "mismatch"
            upload_job = latest_job_by_source_kind.get((source_id, "source_upload"))
            upload_state = None if upload_job is None else str(upload_job["state"])
            intake_failed = source["status"] == "failed" and upload_state != "cancelled"
            if integrity_mismatch or intake_failed:
                source_attention_reason: WorkflowNodeReason = (
                    "integrity_mismatch" if integrity_mismatch else "intake_failed"
                )
                source_attention_stage: WorkflowStage = (
                    "canonical" if integrity_mismatch else "intake"
                )
                updated = (
                    str(upload_job["updated_at"])
                    if upload_job is not None
                    else str(source["created_at"])
                )
                attention_candidates.append(
                    (
                        updated,
                        WorkflowReadNextAction(
                            kind="attention_required",
                            source_id=source_id,
                            job_id=None if upload_job is None else str(upload_job["id"]),
                            stage=source_attention_stage,
                            reason_code=source_attention_reason,
                        ),
                    )
                )

        if attention_candidates:
            attention_candidates.sort(key=lambda item: item[0], reverse=True)
            return tuple(summaries), attention_candidates[0][1]

        active_jobs: list[sqlite3.Row] = []
        active_jobs.extend(
            row
            for row in latest_conversion_by_dataset.values()
            if row["state"] in _ACTIVE_JOB_STATES
        )
        active_jobs.extend(
            row
            for (source_id, kind), row in latest_job_by_source_kind.items()
            if kind == "source_upload" and row["state"] in _ACTIVE_JOB_STATES
        )
        if active_jobs:
            active_jobs.sort(key=lambda row: (str(row["updated_at"]), str(row["id"])), reverse=True)
            active = active_jobs[0]
            kind = str(active["kind"])
            dataset_id_value = active["dataset_id"]
            job_detail = workflow_job_detail(dict(active))
            return tuple(summaries), WorkflowReadNextAction(
                kind="wait_for_job",
                dataset_id=(dataset_id_value if type(dataset_id_value) is str else None),
                source_id=str(active["source_id"]),
                job_id=str(active["id"]),
                stage="intake" if kind == "source_upload" else "canonical",
                reason_code=(
                    "intake_in_progress" if kind == "source_upload" else "conversion_in_progress"
                ),
                action=None,
            )

        if not sources:
            return tuple(summaries), WorkflowReadNextAction(
                kind="add_source",
                stage="intake",
                reason_code="no_source",
                action=WorkflowActionRef(kind="open_sources", route=f"/p/{project_id}/sources"),
            )
        if not datasets:
            return tuple(summaries), WorkflowReadNextAction(
                kind="create_dataset",
                stage="canonical",
                reason_code="no_dataset",
                action=WorkflowActionRef(kind="open_datasets", route=f"/p/{project_id}/datasets"),
            )

        uncovered_sources = [
            source
            for source in sources
            if source["status"] == "stored" and str(source["id"]) not in valid_source_ids
        ]
        if uncovered_sources:
            uncovered_sources.sort(
                key=lambda row: (str(row["created_at"]), str(row["id"])), reverse=True
            )
            source_id = str(uncovered_sources[0]["id"])
            return tuple(summaries), WorkflowReadNextAction(
                kind="choose_dataset_for_conversion",
                source_id=source_id,
                stage="canonical",
                reason_code="source_without_version",
                action=WorkflowActionRef(
                    kind="choose_dataset_for_conversion",
                    route=f"/p/{project_id}/sources#source-{source_id}",
                ),
            )

        candidates = [item for item in summaries if item.latest_valid_version is not None]
        if candidates:
            candidates.sort(key=lambda item: (item.last_activity, item.dataset_id), reverse=True)
            chosen = candidates[0]
            version = chosen.latest_valid_version
            next_for_version = self._version_next_action(chosen.latest_valid_nodes)
            if version is not None and next_for_version is not None:
                return tuple(summaries), next_for_version.model_copy(
                    update={"dataset_id": chosen.dataset_id, "version_id": version.version_id}
                )
        return tuple(summaries), None

    @classmethod
    def _version_workflow(
        cls,
        row: sqlite3.Row,
        source: sqlite3.Row | None,
        profile: sqlite3.Row | None,
        project_id: str,
    ) -> DatasetVersionWorkflowOut:
        canonical_valid = cls._is_valid_version(row, project_id, source)
        canonical_reason: WorkflowNodeReason = (
            "canonical_valid"
            if canonical_valid
            else (
                "integrity_mismatch"
                if source is not None and source["integrity_status"] == "mismatch"
                else "publication_metadata_invalid"
            )
        )
        profile_state, profile_reason = cls._profile_state(row, profile)
        nodes = (
            WorkflowNodeOut(
                stage="canonical",
                scope="version",
                state="done" if canonical_valid else "failed",
                reason_code=canonical_reason,
                evidence_refs=(
                    ("dataset_version", "conversion_job", "published_artifact")
                    if canonical_valid
                    else ("dataset_version",)
                ),
            ),
            WorkflowNodeOut(
                stage="baseline_profile",
                state=(profile_state if canonical_valid else "blocked"),
                reason_code=(profile_reason if canonical_valid else "canonical_required"),
                depends_on=("canonical",),
                evidence_refs=("baseline_profile",) if profile_state == "done" else (),
            ),
            WorkflowNodeOut(
                stage="extended_profile",
                state="unavailable",
                reason_code="profile_run_unavailable",
                depends_on=("baseline_profile",),
            ),
            WorkflowNodeOut(
                stage="explore",
                state="unavailable",
                reason_code="explore_unavailable",
                optional=True,
            ),
            WorkflowNodeOut(
                stage="quality",
                state="unavailable",
                reason_code="quality_unavailable",
                depends_on=("baseline_profile",),
            ),
            WorkflowNodeOut(
                stage="cleaning_proposal",
                state="unavailable",
                reason_code="cleaning_proposal_unavailable",
                depends_on=("quality",),
            ),
            WorkflowNodeOut(
                stage="plan",
                state="unavailable",
                reason_code="plan_unavailable",
                depends_on=("baseline_profile",),
            ),
        )
        return DatasetVersionWorkflowOut(
            project_id=project_id,
            dataset_id=str(row["dataset_id"]),
            version_id=str(row["id"]),
            version_number=int(row["version_number"]),
            nodes=nodes,
            next_action=cls._version_next_action(nodes, str(row["dataset_id"]), str(row["id"])),
        )

    @staticmethod
    def _version_next_action(
        nodes: tuple[WorkflowNodeOut, ...],
        dataset_id: str | None = None,
        version_id: str | None = None,
    ) -> WorkflowReadNextAction | None:
        canonical = next(node for node in nodes if node.stage == "canonical")
        if canonical.state == "failed":
            return WorkflowReadNextAction(
                kind="attention_required",
                dataset_id=dataset_id,
                version_id=version_id,
                stage="canonical",
                reason_code=canonical.reason_code,
            )
        baseline = next(node for node in nodes if node.stage == "baseline_profile")
        if baseline.state == "failed":
            return WorkflowReadNextAction(
                kind="attention_required",
                dataset_id=dataset_id,
                version_id=version_id,
                stage="baseline_profile",
                reason_code=baseline.reason_code,
            )
        return WorkflowReadNextAction(
            kind="capability_unavailable",
            dataset_id=dataset_id,
            version_id=version_id,
            stage="quality",
            reason_code="quality_unavailable",
        )

    @classmethod
    def _profile_state(
        cls, version: sqlite3.Row, profile: sqlite3.Row | None
    ) -> tuple[WorkflowNodeState, WorkflowNodeReason]:
        if profile is None:
            return "failed", "baseline_profile_missing"
        if cls._profile_is_consistent(version, profile):
            return "done", "baseline_profile_valid"
        return "failed", "baseline_profile_invalid"

    @staticmethod
    def _profile_is_consistent(version: sqlite3.Row, profile: sqlite3.Row) -> bool:
        try:
            if type(profile["schema_version"]) is not int or profile["schema_version"] != 1:
                return False
            value = loads(str(profile["profile_json"]))
            if not isinstance(value, dict) or value.get("schema_version") != 1:
                return False
            row_count = version["row_count"]
            column_count = version["column_count"]
            row_metric = value.get("row_count")
            columns_value = value.get("columns")
            schema_value = loads(str(version["schema_json"]))
            if (
                type(row_count) is not int
                or type(column_count) is not int
                or type(value.get("column_count")) is not int
                or value.get("column_count") != column_count
                or not isinstance(row_metric, dict)
                or row_metric.get("value") != row_count
                or row_metric.get("accuracy") != "exact"
                or not isinstance(columns_value, list)
                or len(columns_value) != column_count
                or not isinstance(schema_value, list)
                or len(schema_value) != column_count
            ):
                return False
            schema = tuple(ColumnSchema.model_validate(item) for item in schema_value)
            for index, (profile_column, schema_column) in enumerate(
                zip(columns_value, schema, strict=True)
            ):
                if not isinstance(profile_column, dict):
                    return False
                if (
                    profile_column.get("column_id") != schema_column.column_id
                    or profile_column.get("name") != schema_column.name
                    or type(profile_column.get("position")) is not int
                    or profile_column.get("position") != index
                    or profile_column.get("logical_type") != schema_column.logical_type
                ):
                    return False
            return True
        except (KeyError, TypeError, ValueError, ValidationError):
            return False

    @staticmethod
    def _version_not_found() -> DomainError:
        return DomainError(
            "DATASET_VERSION_NOT_FOUND",
            "The requested Dataset Version was not found in this Project.",
            status_code=404,
        )

    def stage_status(self, project_id: str) -> Mapping[WorkflowStage, WorkflowStageState]:
        try:
            with self.database.unit_of_work(write=False) as connection:
                sources = self.repository.workflow_sources(connection, project_id)
                versions = self.repository.workflow_versions(connection, project_id)
                jobs = self.repository.workflow_conversion_jobs(connection, project_id)
        except sqlite3.Error as error:
            raise_sqlite_error(error)

        sources_by_id = {str(row["id"]): row for row in sources}
        valid_versions_by_source: dict[str, int] = {}
        latest_valid_version_by_source: dict[str, sqlite3.Row] = {}
        invalid_version_sources: set[str] = set()
        invalid_versions = 0
        for version in versions:
            source_id = str(version["source_id"])
            if self._is_valid_version(version, project_id, sources_by_id.get(source_id)):
                valid_versions_by_source[source_id] = valid_versions_by_source.get(source_id, 0) + 1
                latest_valid_version_by_source.setdefault(source_id, version)
            else:
                invalid_versions += 1
                invalid_version_sources.add(source_id)

        latest_job: dict[str, sqlite3.Row] = {}
        active_conversions = failed_conversions = cancelled_conversions = 0
        for job in jobs:
            source_id = str(job["source_id"])
            state = str(job["state"])
            latest_job.setdefault(source_id, job)
            active_conversions += int(state in _ACTIVE_JOB_STATES)
            failed_conversions += int(state == "failed")
            cancelled_conversions += int(state == "cancelled")

        covered = set(valid_versions_by_source)
        stored_source_ids = {
            source_id for source_id, row in sources_by_id.items() if row["status"] == "stored"
        }
        integrity_mismatch_sources = sum(
            sources_by_id[source_id]["integrity_status"] == "mismatch"
            for source_id in stored_source_ids
        )
        uncovered = stored_source_ids - covered
        unresolved_failed = sum(
            latest_job.get(source_id) is not None and latest_job[source_id]["state"] == "failed"
            for source_id in stored_source_ids
        )
        cancelled_uncovered = sum(
            latest_job.get(source_id) is not None and latest_job[source_id]["state"] == "cancelled"
            for source_id in uncovered
        )
        successful_jobs_without_versions = sum(
            latest_job.get(source_id) is not None and latest_job[source_id]["state"] == "succeeded"
            for source_id in uncovered
        )
        partial_coverage = bool(covered and uncovered)

        counts = {
            "stored_sources": len(stored_source_ids),
            "integrity_mismatch_sources": integrity_mismatch_sources,
            "duplicate_sources": sum(
                row["duplicate_of"] is not None and row["status"] == "stored" for row in sources
            ),
            "sources_with_valid_versions": len(covered),
            "sources_without_valid_versions": len(uncovered),
            "published_versions": sum(valid_versions_by_source.values()),
            "invalid_versions": invalid_versions,
            "active_conversions": active_conversions,
            "failed_conversions": failed_conversions,
            "cancelled_conversions": cancelled_conversions,
            "unresolved_failed_sources": unresolved_failed,
            "cancelled_uncovered_sources": cancelled_uncovered,
            "successful_jobs_without_versions": successful_jobs_without_versions,
        }

        if (
            invalid_versions
            or integrity_mismatch_sources
            or unresolved_failed
            or cancelled_uncovered
            or successful_jobs_without_versions
        ):
            status = "needs_attention"
        elif active_conversions:
            status = "running"
        elif partial_coverage:
            status = "needs_attention"
        elif not stored_source_ids or not covered:
            status = "not_started"
        else:
            status = "done"

        details: list[WorkflowSourceDetail] = []
        reason_totals: Counter[str] = Counter()
        for detail_index, (source_id, source) in enumerate(sources_by_id.items()):
            intake_status = str(source["status"])
            integrity_status = {
                "ok": "verified",
                "unverified": "unverified",
                "mismatch": "mismatch",
            }.get(source["integrity_status"], "unverified")
            conversion_row = latest_job.get(source_id)
            conversion_job = (
                None if conversion_row is None else workflow_job_detail(dict(conversion_row))
            )
            version_row = latest_valid_version_by_source.get(source_id)
            latest_version = (
                None
                if version_row is None
                else WorkflowVersionDetail(
                    dataset_id=str(version_row["dataset_id"]),
                    version_id=str(version_row["id"]),
                    version_number=int(version_row["version_number"]),
                    row_count=int(version_row["row_count"]),
                    column_count=int(version_row["column_count"]),
                )
            )

            reasons: list[str] = []
            canonical_status: WorkflowStatus
            if intake_status != "stored":
                canonical_status = "not_started"
                reasons.append("source_not_stored")
                reasons.append(
                    "intake_failed" if intake_status == "failed" else "intake_in_progress"
                )
            elif integrity_status == "mismatch":
                canonical_status = "needs_attention"
                reasons.append("integrity_mismatch")
            elif source_id in invalid_version_sources:
                canonical_status = "needs_attention"
                reasons.append("publication_metadata_invalid")
            elif conversion_job is not None and conversion_job.state in _ACTIVE_JOB_STATES:
                canonical_status = "running"
                reasons.append("conversion_in_progress")
            elif conversion_job is not None and conversion_job.state == "failed":
                canonical_status = "needs_attention"
                reasons.append("conversion_failed")
            elif conversion_job is not None and conversion_job.state == "cancelled":
                canonical_status = "done" if latest_version is not None else "needs_attention"
                reasons.append("conversion_cancelled")
            elif (
                conversion_job is not None
                and conversion_job.state == "succeeded"
                and latest_version is None
            ):
                canonical_status = "needs_attention"
                reasons.append("conversion_result_missing")
            elif latest_version is not None:
                canonical_status = "done"
            else:
                canonical_status = "not_started"
                reasons.append("canonical_not_started")

            for reason in reasons:
                reason_totals[reason] += 1
            if detail_index >= WORKFLOW_SOURCE_DETAILS_LIMIT:
                continue
            source_route = f"/p/{project_id}/sources#source-{source_id}"
            if conversion_job is not None and conversion_job.state in _ACTIVE_JOB_STATES:
                action = WorkflowNextAction(label="View progress", route=source_route)
            elif conversion_job is not None and conversion_job.state in {"failed", "cancelled"}:
                action = WorkflowNextAction(label="Review conversion", route=source_route)
            elif latest_version is not None:
                action = WorkflowNextAction(
                    label="Open Dataset Version",
                    route=(
                        f"/p/{project_id}/datasets/{latest_version.dataset_id}"
                        f"/versions/{latest_version.version_id}"
                    ),
                )
            elif canonical_status == "needs_attention":
                action = WorkflowNextAction(label="Review conversion", route=source_route)
            elif intake_status != "stored":
                action = WorkflowNextAction(label="Review intake", route=source_route)
            else:
                action = WorkflowNextAction(label="Create Dataset Version", route=source_route)

            details.append(
                WorkflowSourceDetail(
                    source_id=source_id,
                    filename=str(source["original_name"]),
                    intake_status=cast(WorkflowIntakeStatus, intake_status),
                    integrity_status=cast(WorkflowIntegrityStatus, integrity_status),
                    duplicate_content=source["duplicate_of"] is not None,
                    canonical_status=canonical_status,
                    latest_valid_version=latest_version,
                    conversion_job=conversion_job,
                    reason_codes=tuple(cast(WorkflowReasonCode, reason) for reason in reasons),
                    next_action=action,
                )
            )

        reason_counts = tuple(
            WorkflowReasonCount(code=code, count=count)  # type: ignore[arg-type]
            for code, count in sorted(reason_totals.items())
        )

        return {
            "canonical": WorkflowStageState(
                status=cast(WorkflowStatus, status),
                detail_counts=counts,
                reason_counts=reason_counts,
                source_details=tuple(details),
                source_details_truncated=len(sources) > WORKFLOW_SOURCE_DETAILS_LIMIT,
                next_action=WorkflowNextAction(
                    label="Open Sources", route=f"/p/{project_id}/sources"
                ),
            )
        }

    @classmethod
    def _is_valid_version(
        cls,
        row: sqlite3.Row,
        project_id: str,
        source: sqlite3.Row | None,
    ) -> bool:
        try:
            if source is None or source["status"] != "stored":
                return False
            if source["integrity_status"] == "mismatch":
                return False
            source_hash = source["sha256"]
            source_size = source["size_bytes"]
            source_path = source["stored_rel_path"]
            source_format = source["detected_format"]
            dataset_id = str(row["dataset_id"])
            source_id = str(row["source_id"])
            job_id = str(row["job_id"])
            parquet_id = str(row["parquet_artifact_id"])
            row_count = row["row_count"]
            column_count = row["column_count"]
            parquet_hash = row["parquet_sha256"]
            parquet_size = row["parquet_size_bytes"]

            if not cls._is_hash(source_hash) or not cls._is_hash(parquet_hash):
                return False
            if type(source_size) is not int or source_size < 0:
                return False
            if not cls._safe_source_path(source_path, project_id):
                return False
            if row["source_record_sha256"] != row["source_sha256"]:
                return False
            if source_size != row["source_size_bytes"]:
                return False
            if type(row_count) is not int or row_count < 1:
                return False
            if type(column_count) is not int or column_count < 1:
                return False
            if type(row["version_number"]) is not int or row["version_number"] < 1:
                return False
            if type(parquet_size) is not int or parquet_size <= 0:
                return False

            if (
                row["conversion_job_id"] != job_id
                or row["conversion_job_project_id"] != project_id
                or row["conversion_job_source_id"] != source_id
                or row["conversion_job_kind"] != "source_conversion"
                or row["conversion_job_state"] != "succeeded"
                or row["conversion_job_dataset_id"] != dataset_id
                or row["dataset_record_id"] != dataset_id
                or row["dataset_project_id"] != project_id
                or row["parquet_record_id"] != parquet_id
                or row["parquet_project_id"] != project_id
                or row["parquet_source_id"] != source_id
                or row["parquet_job_id"] != job_id
                or row["parquet_kind"] != "typed_parquet"
                or row["parquet_state"] != "published"
                or not cls._is_hash(row["parquet_sha256"])
                or type(row["parquet_owns_file"]) is not int
            ):
                return False
            if row["conversion_job_result_json"] is None:
                return False

            schema_value = loads(str(row["schema_json"]))
            if not isinstance(schema_value, list):
                return False
            columns = tuple(ColumnSchema.model_validate(item) for item in schema_value)
            if len(columns) != column_count or tuple(item.position for item in columns) != tuple(
                range(column_count)
            ):
                return False

            manifest = loads(str(row["conversion_manifest_json"]))
            if not isinstance(manifest, dict):
                return False
            if (
                manifest.get("schema_version") != 1
                or type(manifest.get("schema_version")) is not int
                or manifest.get("source_sha256") != source_hash
                or manifest.get("source_size_bytes") != source_size
                or manifest.get("row_count") != row_count
                or manifest.get("column_count") != column_count
                or type(manifest.get("source_size_bytes")) is not int
                or type(manifest.get("row_count")) is not int
                or type(manifest.get("column_count")) is not int
                or manifest.get("source_format") != source_format
            ):
                return False
            fingerprint = sha256([column.model_dump(mode="json") for column in columns])
            raw_id = row["raw_text_artifact_id"]
            manifest_fingerprint = manifest.get("schema_fingerprint")
            if manifest_fingerprint is not None and manifest_fingerprint != fingerprint:
                return False
            if raw_id is not None and manifest_fingerprint != fingerprint:
                return False

            job_result = loads(str(row["conversion_job_result_json"]))
            if (
                not isinstance(job_result, dict)
                or job_result.get("dataset_id") != row["dataset_id"]
                or job_result.get("dataset_version_id") != row["id"]
                or job_result.get("artifact_id") != parquet_id
                or type(job_result.get("row_count")) is not int
                or job_result.get("row_count") != row_count
                or job_result.get("schema_fingerprint") != fingerprint
            ):
                return False

            typed = manifest.get("typed_artifact")
            if not isinstance(typed, dict) or not cls._artifact_manifest_matches(
                typed,
                artifact_id=parquet_id,
                expected_path=(
                    source_path
                    if raw_id is None
                    else cls._artifact_path(project_id, "typed_parquet", parquet_id)
                ),
                size=parquet_size,
                digest=parquet_hash,
            ):
                return False

            if raw_id is None:
                return cls._valid_original_parquet(
                    row, manifest, typed, source_hash, source_size, source_path
                )
            raw_manifest = manifest.get("raw_text_artifact")
            raw_size = row["raw_size_bytes"]
            raw_hash = row["raw_sha256"]
            raw_path = row["raw_rel_path"]
            if (
                row["raw_record_id"] != raw_id
                or row["raw_project_id"] != project_id
                or row["raw_source_id"] != source_id
                or row["raw_job_id"] != job_id
                or row["raw_kind"] != "raw_text_parquet"
                or row["raw_state"] != "published"
                or row["raw_owns_file"] != 1
                or type(raw_size) is not int
                or raw_size <= 0
                or not cls._is_hash(raw_hash)
                or not cls._artifact_manifest_matches(
                    raw_manifest,
                    artifact_id=str(raw_id),
                    expected_path=cls._artifact_path(project_id, "raw_text_parquet", str(raw_id)),
                    size=raw_size,
                    digest=raw_hash,
                )
                or row["parquet_owns_file"] != 1
                or manifest.get("conversion_engine") != "duckdb"
                or manifest.get("schema_policy") != "raw_text_then_full_data_census_v1"
            ):
                return False
            return bool(
                row["parquet_rel_path"]
                == cls._artifact_path(project_id, "typed_parquet", parquet_id)
                and raw_path == cls._artifact_path(project_id, "raw_text_parquet", str(raw_id))
            )
        except (KeyError, TypeError, ValueError, ValidationError):
            return False

    @classmethod
    def _valid_original_parquet(
        cls,
        row: sqlite3.Row,
        manifest: dict[str, object],
        typed: dict[str, object],
        source_hash: str,
        source_size: int,
        source_path: str,
    ) -> bool:
        return (
            manifest.get("conversion_engine") == "pyarrow_validation"
            and manifest.get("validation") == "full_batch_decode"
            and cls._manifest_schema_matches(manifest.get("source_schema"), row["schema_json"])
            and typed.get("references_original_source") is True
            and row["parquet_owns_file"] == 0
            and row["parquet_rel_path"] == source_path
            and row["parquet_size_bytes"] == source_size
            and row["parquet_sha256"] == source_hash
        )

    @staticmethod
    def _manifest_schema_matches(value: object, schema_json: str) -> bool:
        try:
            if not isinstance(value, list):
                return False
            manifest_columns = tuple(ColumnSchema.model_validate(item) for item in value)
            stored_columns = loads(schema_json)
            if not isinstance(stored_columns, list):
                return False
            version_columns = tuple(ColumnSchema.model_validate(item) for item in stored_columns)
            return manifest_columns == version_columns
        except (TypeError, ValueError, ValidationError):
            return False

    @classmethod
    def _artifact_manifest_matches(
        cls,
        value: object,
        *,
        artifact_id: str,
        expected_path: str,
        size: int,
        digest: str,
    ) -> bool:
        return (
            isinstance(value, dict)
            and type(value.get("id")) is str
            and value.get("id") == artifact_id
            and type(value.get("relative_path")) is str
            and value.get("relative_path") == expected_path
            and type(value.get("size_bytes")) is int
            and value.get("size_bytes") == size
            and CanonicalDataWorkflowProvider._is_hash(value.get("sha256"))
            and value.get("sha256") == digest
        )

    @staticmethod
    def _artifact_path(project_id: str, kind: str, artifact_id: str) -> str:
        return f"projects/{project_id}/artifacts/{kind}/{artifact_id}/data.parquet"

    @staticmethod
    def _is_hash(value: object) -> bool:
        return isinstance(value, str) and _SHA256.fullmatch(value) is not None

    @staticmethod
    def _safe_source_path(value: object, project_id: str) -> bool:
        if not isinstance(value, str) or not value.startswith(f"projects/{project_id}/originals/"):
            return False
        path = PurePosixPath(value)
        return bool(
            not path.is_absolute()
            and ".." not in path.parts
            and "\\" not in value
            and ":" not in value
            and "\x00" not in value
        )
