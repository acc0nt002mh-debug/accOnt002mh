from __future__ import annotations

import base64
import hashlib

import pytest

from app.core.canonical_json import canonical_bytes
from app.core.cursor import (
    CursorPosition,
    decode_cursor,
    encode_cursor,
    order_fingerprint,
)
from app.core.errors import DomainError

_ID = "00000000000000000000000001"


def _token(payload: bytes) -> str:
    return base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")


def test_cursor_round_trip_is_unsigned_and_fingerprints_the_implicit_id_key() -> None:
    token = encode_cursor(
        sort_value="2026-12-03T00:00:00.000000Z",
        last_id=_ID,
        sort_field="created_at",
        direction="desc",
        status="active",
    )

    assert "." not in token
    assert order_fingerprint("name", "asc") == hashlib.sha256(b"name:asc,id:asc").hexdigest()[:16]
    assert (
        order_fingerprint("created_at", "desc")
        == hashlib.sha256(b"created_at:desc,id:asc").hexdigest()[:16]
    )
    assert decode_cursor(
        token,
        sort_field="created_at",
        direction="desc",
        status="active",
    ) == CursorPosition(sort_value="2026-12-03T00:00:00.000000Z", last_id=_ID)


def test_structurally_valid_forged_position_is_not_claimed_as_authenticated() -> None:
    payload = {
        "v": 1,
        "k": ["client-chosen-position", _ID],
        "o": order_fingerprint("name", "asc"),
        "s": "projects:active",
    }
    decoded = decode_cursor(
        _token(canonical_bytes(payload)),
        sort_field="name",
        direction="asc",
        status="active",
    )

    assert decoded.sort_value == "client-chosen-position"


@pytest.mark.parametrize(
    ("token", "sort_field", "direction", "status"),
    [
        ("not base64", "created_at", "desc", "active"),
        (_token(b"[]"), "created_at", "desc", "active"),
        (
            _token(b'{"v":true,"k":["x","y"],"o":"0123456789abcdef","s":"projects:active"}'),
            "created_at",
            "desc",
            "active",
        ),
        (
            _token(b'{"v":1,"k":["x","y"],"o":"0123456789abcdef","s":"projects:active","extra":0}'),
            "created_at",
            "desc",
            "active",
        ),
        (
            _token(b'{"v":1,"v":1,"k":["x","y"],"o":"0123456789abcdef","s":"projects:active"}'),
            "created_at",
            "desc",
            "active",
        ),
    ],
)
def test_cursor_rejects_malformed_payloads_without_echoing_content(
    token: str,
    sort_field: str,
    direction: str,
    status: str,
) -> None:
    with pytest.raises(DomainError) as error:
        decode_cursor(
            token,
            sort_field=sort_field,  # type: ignore[arg-type]
            direction=direction,  # type: ignore[arg-type]
            status=status,  # type: ignore[arg-type]
        )
    assert error.value.code == "CURSOR_INVALID"
    assert token not in error.value.detail


@pytest.mark.parametrize(
    ("sort_field", "direction", "status"),
    [
        ("updated_at", "asc", "active"),
        ("created_at", "desc", "archived"),
    ],
)
def test_cursor_scope_and_order_are_request_bound(
    sort_field: str,
    direction: str,
    status: str,
) -> None:
    token = encode_cursor(
        sort_value="value",
        last_id=_ID,
        sort_field="created_at",
        direction="desc",
        status="active",
    )

    with pytest.raises(DomainError, match="cursor"):
        decode_cursor(
            token,
            sort_field=sort_field,  # type: ignore[arg-type]
            direction=direction,  # type: ignore[arg-type]
            status=status,  # type: ignore[arg-type]
        )
