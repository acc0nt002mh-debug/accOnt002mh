from __future__ import annotations

import re
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from app.core.errors import DomainError, problem_response
from app.core.logging import log_internal_exception


def _request_id(request: Request) -> str:
    return str(getattr(request.state, "request_id", "missing-request-id"))


def _validation_errors(exc: RequestValidationError) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    for error in exc.errors():
        raw_location = error.get("loc", ())
        location = (
            [part for part in raw_location if isinstance(part, (str, int))]
            if isinstance(raw_location, (list, tuple))
            else []
        )
        raw_code = str(error.get("type", "invalid"))
        code = re.sub(r"[^A-Z0-9_]", "_", raw_code.upper())[:64] or "INVALID"
        errors.append(
            {
                "loc": location,
                "code": code,
                "message": "The supplied value is invalid.",
            }
        )
    return errors


def register_problem_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def domain_error_handler(request: Request, exc: DomainError) -> JSONResponse:
        return problem_response(
            request_id=_request_id(request),
            path=request.url.path,
            status_code=exc.status_code,
            code=exc.code,
            title=exc.code.replace("_", " ").title(),
            detail=exc.detail,
            retryable=exc.retryable,
            errors=exc.errors,
            context=exc.context,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        return problem_response(
            request_id=_request_id(request),
            path=request.url.path,
            status_code=422,
            code="VALIDATION_ERROR",
            title="Validation failed",
            detail="One or more request fields are invalid.",
            errors=_validation_errors(exc),
        )

    @app.exception_handler(HTTPException)
    async def http_error_handler(request: Request, exc: HTTPException) -> JSONResponse:
        status_code = exc.status_code
        if status_code == 401:
            status_code = 404
        if not 400 <= status_code <= 599:
            status_code = 500

        if status_code == 404:
            code, title, detail = (
                "NOT_FOUND",
                "Not found",
                "The requested resource was not found.",
            )
        elif status_code == 405:
            code, title, detail = (
                "METHOD_NOT_ALLOWED",
                "Method not allowed",
                "The request method is not allowed.",
            )
        elif status_code == 500:
            code, title, detail = (
                "INTERNAL_ERROR",
                "Internal server error",
                "The backend encountered an internal error.",
            )
        else:
            try:
                title = HTTPStatus(status_code).phrase
            except ValueError:
                title = "Request failed"
            code = "HTTP_ERROR"
            detail = "The request could not be completed."

        return problem_response(
            request_id=_request_id(request),
            path=request.url.path,
            status_code=status_code,
            code=code,
            title=title,
            detail=detail,
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        request_id = _request_id(request)
        log_internal_exception(request_id, exc)
        return problem_response(
            request_id=request_id,
            path=request.url.path,
            status_code=500,
            code="INTERNAL_ERROR",
            title="Internal server error",
            detail="The backend encountered an internal error.",
        )
