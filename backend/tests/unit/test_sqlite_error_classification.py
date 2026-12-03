from __future__ import annotations

import json
import logging
import sqlite3

import pytest

from app.core.errors import problem_response
from app.projects.service import _sqlite_domain_error


def _error_with_code(code: int, message: str) -> sqlite3.OperationalError:
    error = sqlite3.OperationalError(message)
    setattr(error, "sqlite_errorcode", code)
    return error


def _problem_for(error: sqlite3.Error) -> tuple[int, dict[str, object]]:
    mapped = _sqlite_domain_error(error)
    assert mapped is not None
    response = problem_response(
        request_id="request-1",
        path="/api/v1/projects",
        status_code=mapped.status_code,
        code=mapped.code,
        title=mapped.code.replace("_", " ").title(),
        detail=mapped.detail,
        retryable=mapped.retryable,
    )
    return response.status_code, json.loads(response.body)


@pytest.mark.parametrize(
    "code",
    [sqlite3.SQLITE_BUSY, sqlite3.SQLITE_BUSY_RECOVERY, sqlite3.SQLITE_BUSY_SNAPSHOT],
)
def test_sqlite_busy_codes_map_to_retryable_503_problem(code: int) -> None:
    error = _error_with_code(code, "private SQL and C:\\private\\meta.sqlite3")

    status_code, body = _problem_for(error)

    assert status_code == 503
    assert body["code"] == "DATABASE_BUSY"
    assert body["retryable"] is True
    assert "private SQL" not in str(body)
    assert "meta.sqlite3" not in str(body)


def test_sqlite_locked_is_sanitized_internal_error_and_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    error = _error_with_code(
        sqlite3.SQLITE_LOCKED_SHAREDCACHE,
        "SELECT private_rows FROM C:\\private\\meta.sqlite3",
    )

    with caplog.at_level(logging.ERROR, logger="xagenticdb"):
        status_code, body = _problem_for(error)

    assert status_code == 500
    assert body["code"] == "INTERNAL_ERROR"
    assert body["retryable"] is False
    assert "SQLITE_LOCKED" in caplog.text
    assert str(sqlite3.SQLITE_LOCKED_SHAREDCACHE) in caplog.text
    assert "private_rows" not in caplog.text
    assert "meta.sqlite3" not in caplog.text
    assert "private_rows" not in str(body)
    assert "meta.sqlite3" not in str(body)


def test_sqlite_error_message_alone_does_not_classify_contention() -> None:
    error = sqlite3.OperationalError("database is locked")

    assert _sqlite_domain_error(error) is None
