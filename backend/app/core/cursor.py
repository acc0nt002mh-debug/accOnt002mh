from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, Literal

from app.core.canonical_json import canonical_bytes
from app.core.errors import DomainError

SortDirection = Literal["asc", "desc"]
PROJECT_SORT_FIELDS = frozenset({"created_at", "name", "updated_at"})
_FINGERPRINT_PATTERN = re.compile(r"^[0-9a-f]{16}$")
_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
_MAX_TOKEN_LENGTH = 4096


@dataclass(frozen=True, slots=True)
class CursorPosition:
    sort_value: str
    last_id: str


def order_fingerprint(sort_field: str, direction: SortDirection) -> str:
    if sort_field not in PROJECT_SORT_FIELDS or direction not in ("asc", "desc"):
        raise ValueError("Unsupported project cursor order.")
    # D-065 requires the implicit id key and its direction to be fingerprinted too.
    description = f"{sort_field}:{direction},id:{direction}".encode("ascii")
    return hashlib.sha256(description).hexdigest()[:16]


def _invalid_cursor() -> DomainError:
    return DomainError(
        "CURSOR_INVALID",
        "The cursor is invalid for this project list.",
        status_code=400,
    )


def encode_cursor(
    *,
    sort_value: str,
    last_id: str,
    sort_field: str,
    direction: SortDirection,
    status: Literal["active", "archived"],
) -> str:
    if type(sort_value) is not str or type(last_id) is not str:
        raise TypeError("Project cursor position values must be strings.")
    payload = {
        "v": 1,
        "k": [sort_value, last_id],
        "o": order_fingerprint(sort_field, direction),
        "s": f"projects:{status}",
    }
    return base64.urlsafe_b64encode(canonical_bytes(payload)).rstrip(b"=").decode("ascii")


def _object_without_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON object key.")
        result[key] = value
    return result


def decode_cursor(
    token: str,
    *,
    sort_field: str,
    direction: SortDirection,
    status: Literal["active", "archived"],
) -> CursorPosition:
    try:
        if (
            not isinstance(token, str)
            or not token
            or len(token) > _MAX_TOKEN_LENGTH
            or not _TOKEN_PATTERN.fullmatch(token)
        ):
            raise ValueError("Invalid base64url token.")
        encoded = token.encode("ascii")
        raw = base64.b64decode(
            encoded + b"=" * ((4 - len(encoded) % 4) % 4),
            altchars=b"-_",
            validate=True,
        )
        if base64.urlsafe_b64encode(raw).rstrip(b"=") != encoded:
            raise ValueError("Non-canonical base64url token.")
        payload = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_object_without_duplicate_keys,
        )
        if type(payload) is not dict or set(payload) != {"v", "k", "o", "s"}:
            raise ValueError("Unexpected cursor structure.")
        if type(payload["v"]) is not int or payload["v"] != 1:
            raise ValueError("Unsupported cursor version.")
        values = payload["k"]
        if (
            type(values) is not list
            or len(values) != 2
            or type(values[0]) is not str
            or type(values[1]) is not str
        ):
            raise ValueError("Invalid cursor position.")
        expected_order = order_fingerprint(sort_field, direction)
        if (
            type(payload["o"]) is not str
            or not _FINGERPRINT_PATTERN.fullmatch(payload["o"])
            or payload["o"] != expected_order
        ):
            raise ValueError("Cursor order does not match.")
        if payload["s"] != f"projects:{status}":
            raise ValueError("Cursor scope does not match.")
        return CursorPosition(sort_value=values[0], last_id=values[1])
    except (ValueError, TypeError, UnicodeDecodeError, binascii.Error, json.JSONDecodeError):
        raise _invalid_cursor() from None
