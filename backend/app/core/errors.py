from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from starlette.responses import JSONResponse

HARDENING_HEADERS = {
    "X-API-Version": "1",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "X-Frame-Options": "DENY",
}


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
    body: dict[str, Any] = {
        "type": f"urn:xadb:error:{code}",
        "title": title,
        "status": status_code,
        "code": code,
        "detail": detail,
        "instance": path,
        "request_id": request_id,
        "retryable": retryable,
    }
    if errors is not None:
        body["errors"] = list(errors)

    headers = {**HARDENING_HEADERS, "X-Request-ID": request_id}
    return JSONResponse(
        status_code=status_code,
        content=body,
        headers=headers,
        media_type="application/problem+json",
    )
