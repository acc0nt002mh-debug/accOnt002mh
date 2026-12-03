from __future__ import annotations

import logging
import sqlite3
from typing import NoReturn

from app.core.errors import DomainError

_LOGGER = logging.getLogger("xagenticdb")


def sqlite_domain_error(error: sqlite3.Error) -> DomainError | None:
    code = getattr(error, "sqlite_errorcode", None)
    if not isinstance(code, int):
        return None
    primary_code = code & 0xFF
    if primary_code == sqlite3.SQLITE_BUSY:
        return DomainError(
            "DATABASE_BUSY",
            "The database is temporarily busy. Retry the request.",
            status_code=503,
            retryable=True,
        )
    if primary_code == sqlite3.SQLITE_LOCKED:
        _LOGGER.error("SQLite returned SQLITE_LOCKED (error code=%s).", code)
        return DomainError(
            "INTERNAL_ERROR",
            "The backend encountered an internal error.",
            status_code=500,
        )
    return None


def raise_sqlite_error(error: sqlite3.Error) -> NoReturn:
    mapped = sqlite_domain_error(error)
    if mapped is not None:
        raise mapped from error
    raise error
