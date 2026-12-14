from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.v1.deps import get_dataset_service
from app.api.v1.response_docs import problem_responses, success_response
from app.datasets.models import (
    DatasetCreateIn,
    DatasetSummary,
    DatasetVersion,
    DatasetVersionDetail,
)
from app.datasets.service import DatasetService
from app.projects.models import DatasetVersionWorkflowOut

router = APIRouter(prefix="/projects")
DatasetServiceDependency = Annotated[DatasetService, Depends(get_dataset_service)]
_READ_ERRORS = {
    403: "Origin, fetch metadata, or client-header validation failed.",
    421: "The request host is not allowed.",
    422: "The request is invalid.",
    500: "The backend encountered an internal error.",
    503: "The database is busy; retry the request.",
}
_WRITE_ERRORS = {
    **_READ_ERRORS,
    409: "The Project is archived or the Dataset name already exists.",
    422: "The Dataset request is invalid.",
}


@router.post(
    "/{pid}/datasets",
    status_code=status.HTTP_201_CREATED,
    response_model=DatasetSummary,
    operation_id="create_project_dataset",
    responses={
        **problem_responses(_WRITE_ERRORS),
        201: success_response("Named Dataset created in the Project."),
    },
)
def create_project_dataset(
    pid: str, body: DatasetCreateIn, datasets: DatasetServiceDependency
) -> DatasetSummary:
    return datasets.create_dataset(pid, body)


@router.get(
    "/{pid}/datasets",
    response_model=tuple[DatasetSummary, ...],
    operation_id="list_project_datasets",
    openapi_extra={"x-xadb-read-only": True},
    responses={
        **problem_responses({**_READ_ERRORS, 404: "The Project was not found."}),
        200: success_response("Project Dataset records returned."),
    },
)
def list_project_datasets(
    pid: str, datasets: DatasetServiceDependency
) -> tuple[DatasetSummary, ...]:
    return datasets.list_datasets(pid)


@router.get(
    "/{pid}/datasets/{did}",
    response_model=DatasetSummary,
    operation_id="get_project_dataset",
    openapi_extra={"x-xadb-read-only": True},
    responses={
        **problem_responses({**_READ_ERRORS, 404: "The Dataset was not found in this Project."}),
        200: success_response("Project Dataset record returned."),
    },
)
def get_project_dataset(pid: str, did: str, datasets: DatasetServiceDependency) -> DatasetSummary:
    return datasets.get_dataset(pid, did)


@router.get(
    "/{pid}/datasets/{did}/versions",
    response_model=tuple[DatasetVersion, ...],
    operation_id="list_dataset_versions",
    openapi_extra={"x-xadb-read-only": True},
    responses={
        **problem_responses({**_READ_ERRORS, 404: "The Dataset was not found in this Project."}),
        200: success_response("Dataset Version history returned, newest first."),
    },
)
def list_dataset_versions(
    pid: str, did: str, datasets: DatasetServiceDependency
) -> tuple[DatasetVersion, ...]:
    return datasets.list_dataset_versions(pid, did)


@router.get(
    "/{pid}/datasets/{did}/versions/{vid}",
    response_model=DatasetVersionDetail,
    operation_id="get_dataset_version",
    openapi_extra={"x-xadb-read-only": True},
    responses={
        **problem_responses(
            {**_READ_ERRORS, 404: "The Dataset Version was not found in this Project and Dataset."}
        ),
        200: success_response("Immutable Dataset Version and local profile returned."),
    },
)
def get_dataset_version(
    pid: str,
    did: str,
    vid: str,
    datasets: DatasetServiceDependency,
) -> DatasetVersionDetail:
    return datasets.get_version_detail(pid, did, vid)


@router.get(
    "/{pid}/datasets/{did}/versions/{vid}/workflow",
    response_model=DatasetVersionWorkflowOut,
    operation_id="get_dataset_version_workflow",
    openapi_extra={"x-xadb-read-only": True},
    responses={
        **problem_responses(
            {**_READ_ERRORS, 404: "The Dataset Version was not found in this Project and Dataset."}
        ),
        200: success_response("Dataset Version workflow returned from persisted evidence."),
    },
)
def get_dataset_version_workflow(
    pid: str,
    did: str,
    vid: str,
    datasets: DatasetServiceDependency,
) -> DatasetVersionWorkflowOut:
    return datasets.get_version_workflow(pid, did, vid)
