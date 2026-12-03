from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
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
_CONTEXT_KEY = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_SAFE_CONTEXT_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


def _safe_context(
    context: Mapping[str, str | int | float | bool | None] | None,
) -> dict[str, str | int | float | bool | None] | None:
    if context is None:
        return None
    safe: dict[str, str | int | float | bool | None] = {}
    for key, value in context.items():
        if type(key) is not str or not _CONTEXT_KEY.fullmatch(key):
            raise ValueError("Problem context keys must be safe identifiers.")
        if key.endswith("_id"):
            if value is not None and (
                not isinstance(value, str) or not _SAFE_CONTEXT_ID.fullmatch(value)
            ):
                raise ValueError("Problem context IDs must not contain paths or sensitive text.")
        elif key.endswith("_count"):
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, int) or value < 0
            ):
                raise ValueError("Problem context counts must be non-negative integers.")
        else:
            raise ValueError("Problem context may contain only IDs and counts.")
        safe[key] = value
    return safe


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
        context: Mapping[str, str | int | None] | None = None,
    ) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.status_code = status_code
        self.retryable = retryable
        self.errors = errors
        self.context = _safe_context(context)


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
    context: Mapping[str, str | int | float | bool | None] | None = None,
) -> JSONResponse:
    problem_errors = (
        [ProblemFieldError.model_validate(error) for error in errors]
        if errors is not None
        else None
    )
    try:
        safe_context = _safe_context(context)
    except Exception:
        # Context is optional diagnostic metadata. Fail closed if it was mutated
        # or malformed after DomainError construction.
        safe_context = None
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
        context=safe_context,
    ).model_dump(mode="json", exclude_none=True)

    headers = {**HARDENING_HEADERS, "X-Request-ID": request_id}
    return JSONResponse(
        status_code=status_code,
        content=body,
        headers=headers,
        media_type="application/problem+json",
    )
