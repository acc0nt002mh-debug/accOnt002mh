from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.v1.deps import get_planner_service
from app.api.v1.response_docs import problem_responses, success_response
from app.planner.models import AnalysisPlan, AnalysisPlanRequest
from app.planner.service import PlannerService

router = APIRouter(prefix="/projects")
PlannerServiceDependency = Annotated[PlannerService, Depends(get_planner_service)]
_ERRORS = {
    403: "Origin, fetch metadata, or client-header validation failed.",
    404: "The Dataset Version was not found in this Project.",
    421: "The request host is not allowed.",
    422: "The analysis intent is invalid.",
    500: "The backend encountered an internal error.",
    503: "The database is busy; retry the request.",
}


@router.post(
    "/{pid}/datasets/{did}/versions/{vid}/plans",
    response_model=AnalysisPlan,
    operation_id="plan_dataset_analysis",
    responses={
        **problem_responses(_ERRORS),
        200: success_response("A deterministic, planning-only proposal was generated locally."),
    },
)
def plan_dataset_analysis(
    pid: str,
    did: str,
    vid: str,
    request: AnalysisPlanRequest,
    planner: PlannerServiceDependency,
) -> AnalysisPlan:
    return planner.create_plan(pid, did, vid, request)
