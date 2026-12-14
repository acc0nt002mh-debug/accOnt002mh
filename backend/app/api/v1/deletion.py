from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, status

from app.api.v1.deps import get_deletion_service
from app.api.v1.response_docs import problem_responses, success_response
from app.core.errors import DomainError
from app.deletion.models import (
    DatasetVersionDeletionConfirmIn,
    DatasetVersionDeletionPreviewOut,
    DeletionEventBatch,
    DeletionOperationOut,
)
from app.deletion.service import DeletionService

router = APIRouter(prefix="/projects")
DeletionServiceDependency = Annotated[DeletionService, Depends(get_deletion_service)]
_ERRORS = {
    403: "Origin and local-client validation failed.",
    404: "The scoped Dataset Version or deletion operation was not found.",
    409: "The preview is stale, expired, or the operation cannot be retried.",
    422: "The deletion request is invalid or lacks explicit confirmation.",
    500: "The backend encountered an internal error.",
    503: "The database or local artifact storage is temporarily unavailable.",
}


@router.post(
    "/{pid}/datasets/{did}/versions/{vid}/deletion-preview",
    response_model=DatasetVersionDeletionPreviewOut,
    operation_id="preview_dataset_version_deletion",
    responses={
        **problem_responses(_ERRORS),
        200: success_response("A scoped Dataset Version deletion impact preview was created."),
    },
)
def preview_dataset_version_deletion(
    pid: str, did: str, vid: str, deletions: DeletionServiceDependency
) -> DatasetVersionDeletionPreviewOut:
    return deletions.preview_dataset_version(pid, did, vid)


@router.get(
    "/{pid}/datasets/{did}/versions/{vid}/deletion-operation",
    response_model=DeletionOperationOut,
    operation_id="get_dataset_version_deletion_operation",
    openapi_extra={"x-xadb-read-only": True},
    responses={
        **problem_responses(_ERRORS),
        200: success_response(
            "The deletion status for this Project-scoped Dataset Version was returned."
        ),
    },
)
def get_dataset_version_deletion_operation(
    pid: str, did: str, vid: str, deletions: DeletionServiceDependency
) -> DeletionOperationOut:
    return deletions.get_dataset_version_operation(pid, did, vid)


@router.post(
    "/{pid}/deletion-operations/{operation_id}/confirm",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=DeletionOperationOut,
    operation_id="confirm_dataset_version_deletion",
    responses={
        **problem_responses(_ERRORS),
        202: success_response("Permanent deletion was confirmed and queued for safe cleanup."),
    },
)
def confirm_dataset_version_deletion(
    pid: str,
    operation_id: str,
    body: DatasetVersionDeletionConfirmIn,
    deletions: DeletionServiceDependency,
) -> DeletionOperationOut:
    if body.preview_id != operation_id:
        raise DomainError(
            "DELETION_OPERATION_NOT_FOUND",
            "The deletion operation was not found in this Project.",
            status_code=404,
        )
    return deletions.confirm_dataset_version(
        pid,
        preview_id=body.preview_id,
        impact_digest=body.impact_digest,
        explicit_confirmation=body.explicit_confirmation,
    )


@router.get(
    "/{pid}/deletion-operations/{operation_id}",
    response_model=DeletionOperationOut,
    operation_id="get_deletion_operation",
    openapi_extra={"x-xadb-read-only": True},
    responses={
        **problem_responses(_ERRORS),
        200: success_response("The scoped deletion operation status was returned."),
    },
)
def get_deletion_operation(
    pid: str, operation_id: str, deletions: DeletionServiceDependency
) -> DeletionOperationOut:
    return deletions.get_operation(pid, operation_id)


@router.get(
    "/{pid}/deletion-operations/{operation_id}/events",
    response_model=DeletionEventBatch,
    operation_id="get_deletion_operation_events",
    openapi_extra={"x-xadb-read-only": True},
    responses={
        **problem_responses(_ERRORS),
        200: success_response(
            "A status snapshot and durable events after the cursor were returned."
        ),
    },
)
def get_deletion_operation_events(
    pid: str,
    operation_id: str,
    deletions: DeletionServiceDependency,
    after_event_id: int = 0,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> DeletionEventBatch:
    cursor = after_event_id
    if last_event_id is not None:
        if not last_event_id.isdecimal():
            raise DomainError("VALIDATION_ERROR", "The event cursor is invalid.", status_code=422)
        cursor = int(last_event_id)
    return deletions.events(pid, operation_id, cursor)


@router.post(
    "/{pid}/deletion-operations/{operation_id}/retry",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=DeletionOperationOut,
    operation_id="retry_deletion_cleanup",
    responses={
        **problem_responses(_ERRORS),
        202: success_response("Retryable file cleanup was queued."),
    },
)
def retry_deletion_cleanup(
    pid: str, operation_id: str, deletions: DeletionServiceDependency
) -> DeletionOperationOut:
    return deletions.retry_cleanup(pid, operation_id)
