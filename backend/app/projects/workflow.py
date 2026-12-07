from __future__ import annotations

import sqlite3
from collections.abc import Mapping, Sequence
from typing import Protocol

from app.projects.models import (
    ProjectCounts,
    WorkflowOut,
    WorkflowStage,
    WorkflowStageOut,
    WorkflowStageState,
)

WORKFLOW_STAGES: tuple[WorkflowStage, ...] = (
    "intake",
    "canonical",
    "explore",
    "profile",
    "quality",
    "cleaning_proposal",
)


class ProjectCountsProvider(Protocol):
    def counts_for_project(self, project_id: str) -> ProjectCounts: ...


class ActiveWorkProvider(Protocol):
    def has_active_work(self, connection: sqlite3.Connection, project_id: str) -> bool: ...


class StageStatusProvider(Protocol):
    def stage_status(self, project_id: str) -> Mapping[WorkflowStage, WorkflowStageState]: ...


class ZeroProjectCountsProvider:
    def counts_for_project(self, project_id: str) -> ProjectCounts:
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
        for provider in self.providers:
            for stage, state in provider.stage_status(project_id).items():
                if stage not in WORKFLOW_STAGES:
                    raise ValueError("Workflow provider returned an unsupported stage.")
                updates[stage] = state
        stages = tuple(
            WorkflowStageOut(
                stage=stage,
                status=updates[stage].status if stage in updates else "not_started",
                detail_counts=(updates[stage].detail_counts if stage in updates else {}),
                next_action=updates[stage].next_action if stage in updates else None,
            )
            for stage in WORKFLOW_STAGES
        )
        next_stage = next(
            (stage.stage for stage in stages if stage.status != "done"),
            None,
        )
        return WorkflowOut(stages=stages, next_stage=next_stage)
