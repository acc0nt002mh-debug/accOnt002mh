from __future__ import annotations

import hashlib
import json
import math
import unicodedata
from typing import Any


def _normalise(value: Any) -> Any:
    if value is None or type(value) is bool or type(value) is int:
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError("Canonical JSON does not permit NaN or infinity.")
        return value
    if type(value) is str:
        return unicodedata.normalize("NFC", value)
    if type(value) is list:
        return [_normalise(item) for item in value]
    if type(value) is dict:
        result: dict[str, Any] = {}
        for key, item in value.items():
            if type(key) is not str:
                raise TypeError("Canonical JSON object keys must be strings.")
            normalized_key = unicodedata.normalize("NFC", key)
            if normalized_key in result:
                raise ValueError("Canonical JSON keys collide after NFC normalization.")
            result[normalized_key] = _normalise(item)
        return result
    raise TypeError(f"Unsupported canonical JSON value type: {type(value).__name__}.")


def dumps(value: Any) -> str:
    normalized = _normalise(value)
    result = json.dumps(
        normalized,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    # This also rejects unpaired surrogate code points when ensure_ascii=False.
    result.encode("utf-8")
    return result


def _object_from_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, item in pairs:
        normalized_key = unicodedata.normalize("NFC", key)
        if normalized_key in result:
            raise ValueError("JSON object keys collide after NFC normalization.")
        result[normalized_key] = item
    return result


def _reject_non_finite_constant(value: str) -> Any:
    raise ValueError(f"JSON does not permit the {value} constant.")


def loads(value: str | bytes) -> Any:
    """Parse JSON while rejecting duplicate keys and applying canonical NFC rules."""
    parsed = json.loads(
        value,
        object_pairs_hook=_object_from_pairs,
        parse_constant=_reject_non_finite_constant,
    )
    return _normalise(parsed)


def canonical_bytes(value: Any) -> bytes:
    return dumps(value).encode("utf-8")


def sha256(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()
