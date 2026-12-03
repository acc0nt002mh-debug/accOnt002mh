from __future__ import annotations

import sqlite3
from datetime import timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.core.canonical_json import sha256
from app.core.clock import Clock, SystemClock, utc_timestamp

IDEMPOTENCY_TTL = timedelta(hours=24)
IDEMPOTENCY_KEY_MIN_LENGTH = 1
IDEMPOTENCY_KEY_MAX_LENGTH = 128


class IdempotencyRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str
    method: str
    path: str
    request_hash: str
    response_status: int
    response_body: str
    created_at: str
    expires_at: str


def validate_idempotency_key(key: str) -> str:
    if (
        not isinstance(key, str)
        or not IDEMPOTENCY_KEY_MIN_LENGTH <= len(key) <= IDEMPOTENCY_KEY_MAX_LENGTH
        or not key.isascii()
    ):
        from app.core.errors import DomainError

        raise DomainError(
            "VALIDATION_ERROR",
            "The Idempotency-Key header must contain 1 to 128 ASCII characters.",
            status_code=422,
            errors=[
                {
                    "loc": ["header", "Idempotency-Key"],
                    "code": "INVALID_IDEMPOTENCY_KEY",
                    "message": "The Idempotency-Key header is invalid.",
                }
            ],
        )
    return key


class IdempotencyRepository:
    def get(
        self,
        connection: sqlite3.Connection,
        key: str,
        method: str,
        path: str,
    ) -> IdempotencyRecord | None:
        row = connection.execute(
            """
            SELECT "key", method, path, request_hash, response_status,
                   response_body, created_at, expires_at
            FROM idempotency_records
            WHERE "key" = ? AND method = ? AND path = ?
            """,
            (key, method, path),
        ).fetchone()
        return None if row is None else IdempotencyRecord.model_validate(dict(row))

    def insert(self, connection: sqlite3.Connection, record: IdempotencyRecord) -> None:
        connection.execute(
            """
            INSERT INTO idempotency_records (
                "key", method, path, request_hash, response_status,
                response_body, created_at, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.key,
                record.method,
                record.path,
                record.request_hash,
                record.response_status,
                record.response_body,
                record.created_at,
                record.expires_at,
            ),
        )

    def delete(self, connection: sqlite3.Connection, key: str, method: str, path: str) -> None:
        connection.execute(
            'DELETE FROM idempotency_records WHERE "key" = ? AND method = ? AND path = ?',
            (key, method, path),
        )

    def prune_expired(self, connection: sqlite3.Connection, now: str) -> int:
        cursor = connection.execute(
            "DELETE FROM idempotency_records WHERE expires_at <= ?",
            (now,),
        )
        return cursor.rowcount


class IdempotencyStore:
    def __init__(
        self,
        *,
        clock: Clock | None = None,
        repository: IdempotencyRepository | None = None,
    ) -> None:
        self.clock = clock or SystemClock()
        self.repository = repository or IdempotencyRepository()

    def lookup(
        self,
        connection: sqlite3.Connection,
        *,
        key: str | None,
        method: str,
        path: str,
        request_body: Any,
    ) -> IdempotencyRecord | None:
        if not connection.in_transaction:
            raise RuntimeError("Idempotency lookup requires the caller's transaction.")
        if key is None:
            return None
        checked_key = validate_idempotency_key(key)
        request_hash = sha256(request_body)
        now = utc_timestamp(self.clock.now())
        record = self.repository.get(connection, checked_key, method, path)
        if record is None:
            return None
        if record.expires_at <= now:
            self.repository.delete(connection, checked_key, method, path)
            return None
        if record.request_hash != request_hash:
            from app.core.errors import DomainError

            raise DomainError(
                "IDEMPOTENCY_KEY_REUSED",
                "The Idempotency-Key was already used for a different request.",
                status_code=422,
            )
        return record

    def remember(
        self,
        connection: sqlite3.Connection,
        *,
        key: str,
        method: str,
        path: str,
        request_body: Any,
        response_status: int,
        response_body: str,
    ) -> IdempotencyRecord:
        if not connection.in_transaction:
            raise RuntimeError("Idempotency storage requires the caller's transaction.")
        checked_key = validate_idempotency_key(key)
        if response_status != 201:
            raise ValueError("Only successful 201 creation responses may be cached.")
        now = self.clock.now()
        created_at = utc_timestamp(now)
        expires_at = utc_timestamp(now + IDEMPOTENCY_TTL)
        existing = self.repository.get(connection, checked_key, method, path)
        if existing is not None:
            if existing.expires_at <= created_at:
                self.repository.delete(connection, checked_key, method, path)
            else:
                raise RuntimeError("A live idempotency record already exists in this transaction.")
        record = IdempotencyRecord(
            key=checked_key,
            method=method,
            path=path,
            request_hash=sha256(request_body),
            response_status=response_status,
            response_body=response_body,
            created_at=created_at,
            expires_at=expires_at,
        )
        self.repository.insert(connection, record)
        return record

    def prune_expired(self, connection: sqlite3.Connection) -> int:
        if not connection.in_transaction:
            raise RuntimeError("Idempotency pruning requires the caller's transaction.")
        return self.repository.prune_expired(connection, utc_timestamp(self.clock.now()))
