from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from app.core.errors import DomainError
from app.idempotency.store import (
    IdempotencyStore,
    validate_idempotency_key,
)
from app.storage.sqlite import Database


def _count_records(database: Database) -> int:
    with database.connection() as connection:
        return int(connection.execute("SELECT COUNT(*) FROM idempotency_records").fetchone()[0])


def test_idempotency_key_accepts_ascii_without_printable_only_tightening() -> None:
    assert validate_idempotency_key(" ") == " "
    assert validate_idempotency_key("\x00") == "\x00"
    assert validate_idempotency_key("a" * 128) == "a" * 128


@pytest.mark.parametrize("key", ["", "a" * 129, "clé", "🔑"])
def test_idempotency_key_rejects_empty_oversized_or_non_ascii_values(key: str) -> None:
    with pytest.raises(DomainError) as error:
        validate_idempotency_key(key)
    assert error.value.code == "VALIDATION_ERROR"
    assert error.value.errors is not None


def test_store_fingerprints_canonical_request_and_replays_only_the_record(
    database: Database,
    frozen_clock: Any,
) -> None:
    store = IdempotencyStore(clock=frozen_clock)
    request = {"name": "é", "description": None}
    with database.unit_of_work() as connection:
        stored = store.remember(
            connection,
            key="request-1",
            method="POST",
            path="/api/v1/projects",
            request_body=request,
            response_status=201,
            response_body='{"id":"00000000000000000000000001"}',
        )

    with database.unit_of_work(write=False) as connection:
        replay = store.lookup(
            connection,
            key="request-1",
            method="POST",
            path="/api/v1/projects",
            request_body={"description": None, "name": "e\u0301"},
        )

    assert replay == stored
    assert replay is not None
    assert replay.response_status == 201
    assert replay.response_body == '{"id":"00000000000000000000000001"}'


def test_idempotency_scope_includes_key_method_and_path(
    database: Database,
    frozen_clock: Any,
) -> None:
    store = IdempotencyStore(clock=frozen_clock)
    scopes = [
        ("POST", "/api/v1/projects"),
        ("POST", "/api/v1/projects/one"),
        ("PATCH", "/api/v1/projects"),
    ]
    for index, (method, path) in enumerate(scopes):
        with database.unit_of_work() as connection:
            store.remember(
                connection,
                key="same-key",
                method=method,
                path=path,
                request_body={"index": index},
                response_status=201,
                response_body=f'{{"index":{index}}}',
            )

    assert _count_records(database) == 3
    for index, (method, path) in enumerate(scopes):
        with database.unit_of_work(write=False) as connection:
            record = store.lookup(
                connection,
                key="same-key",
                method=method,
                path=path,
                request_body={"index": index},
            )
        assert record is not None
        assert record.response_body == f'{{"index":{index}}}'


def test_reusing_live_key_for_different_request_is_not_cached(
    database: Database,
    frozen_clock: Any,
) -> None:
    store = IdempotencyStore(clock=frozen_clock)
    with database.unit_of_work() as connection:
        store.remember(
            connection,
            key="reuse",
            method="POST",
            path="/api/v1/projects",
            request_body={"name": "First"},
            response_status=201,
            response_body='{"id":"one"}',
        )

    with pytest.raises(DomainError) as error:
        with database.unit_of_work(write=False) as connection:
            store.lookup(
                connection,
                key="reuse",
                method="POST",
                path="/api/v1/projects",
                request_body={"name": "Second"},
            )
    assert error.value.code == "IDEMPOTENCY_KEY_REUSED"
    assert _count_records(database) == 1


def test_expiry_boundary_removes_record_and_allows_key_reuse(
    database: Database,
    frozen_clock: Any,
) -> None:
    store = IdempotencyStore(clock=frozen_clock)
    with database.unit_of_work() as connection:
        original = store.remember(
            connection,
            key="expires",
            method="POST",
            path="/api/v1/projects",
            request_body={"name": "First"},
            response_status=201,
            response_body='{"id":"first"}',
        )

    frozen_clock.advance(timedelta(hours=24) - timedelta(microseconds=1))
    with database.unit_of_work(write=False) as connection:
        assert (
            store.lookup(
                connection,
                key="expires",
                method="POST",
                path="/api/v1/projects",
                request_body={"name": "First"},
            )
            == original
        )

    frozen_clock.advance(timedelta(microseconds=1))
    with database.unit_of_work() as connection:
        assert (
            store.lookup(
                connection,
                key="expires",
                method="POST",
                path="/api/v1/projects",
                request_body={"name": "Second"},
            )
            is None
        )
        replacement = store.remember(
            connection,
            key="expires",
            method="POST",
            path="/api/v1/projects",
            request_body={"name": "Second"},
            response_status=201,
            response_body='{"id":"second"}',
        )
    assert replacement.created_at == original.expires_at
    assert _count_records(database) == 1


def test_only_201_responses_can_be_persisted(database: Database, frozen_clock: Any) -> None:
    store = IdempotencyStore(clock=frozen_clock)
    with pytest.raises(ValueError, match="Only successful 201"):
        with database.unit_of_work() as connection:
            store.remember(
                connection,
                key="not-created",
                method="POST",
                path="/api/v1/projects",
                request_body={"name": "No"},
                response_status=409,
                response_body="{}",
            )
    assert _count_records(database) == 0


def test_idempotency_record_rolls_back_with_caller_transaction(
    database: Database,
    frozen_clock: Any,
) -> None:
    store = IdempotencyStore(clock=frozen_clock)
    with pytest.raises(RuntimeError, match="rollback sentinel"):
        with database.unit_of_work() as connection:
            store.remember(
                connection,
                key="rollback",
                method="POST",
                path="/api/v1/projects",
                request_body={"name": "Rollback"},
                response_status=201,
                response_body="{}",
            )
            raise RuntimeError("rollback sentinel")

    assert _count_records(database) == 0


def test_store_requires_caller_owned_transaction(database: Database) -> None:
    store = IdempotencyStore()
    with database.connection() as connection:
        with pytest.raises(RuntimeError, match="caller"):
            store.lookup(
                connection,
                key=None,
                method="POST",
                path="/api/v1/projects",
                request_body={},
            )


def test_expired_pruning_is_scoped_to_the_caller_transaction(
    database: Database,
    frozen_clock: Any,
) -> None:
    store = IdempotencyStore(clock=frozen_clock)
    with database.unit_of_work() as connection:
        store.remember(
            connection,
            key="old",
            method="POST",
            path="/api/v1/projects",
            request_body={},
            response_status=201,
            response_body="{}",
        )
    frozen_clock.advance(timedelta(hours=24))
    with database.unit_of_work() as connection:
        assert store.prune_expired(connection) == 1
    assert _count_records(database) == 0
