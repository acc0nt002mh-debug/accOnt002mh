from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict
from starlette.responses import JSONResponse

HARDENING_HEADERS = {
    "X-API-Version": "1",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "X-Frame-Options": "DENY",
}


class ProblemFieldError(BaseModel):
    model_config = ConfigDict(extra="forbid")

    loc: list[str | int]
    code: str
    message: str


class Problem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str
    title: str
    status: int
    code: str
    detail: str
    instance: str
    request_id: str
    retryable: bool
    errors: list[ProblemFieldError] | None = None
    context: dict[str, str | int | float | bool | None] | None = None


class DomainError(Exception):
    def __init__(
        self,
        code: str,
        detail: str,
        *,
        status_code: int = 400,
        retryable: bool = False,
        errors: Sequence[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.status_code = status_code
        self.retryable = retryable
        self.errors = errors


def problem_response(
    *,
    request_id: str,
    path: str,
    status_code: int,
    code: str,
    title: str,
    detail: str,
    retryable: bool = False,
    errors: Sequence[dict[str, Any]] | None = None,
) -> JSONResponse:
    problem_errors = (
        [ProblemFieldError.model_validate(error) for error in errors]
        if errors is not None
        else None
    )
    body = Problem(
        type=f"urn:xadb:error:{code}",
        title=title,
        status=status_code,
        code=code,
        detail=detail,
        instance=path,
        request_id=request_id,
        retryable=retryable,
        errors=problem_errors,
    ).model_dump(mode="json", exclude_none=True)

    headers = {**HARDENING_HEADERS, "X-Request-ID": request_id}
    return JSONResponse(
        status_code=status_code,
        content=body,
        headers=headers,
        media_type="application/problem+json",
    )
