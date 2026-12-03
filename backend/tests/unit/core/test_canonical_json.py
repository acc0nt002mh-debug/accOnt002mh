from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pytest

from app.core.canonical_json import canonical_bytes, dumps, loads, sha256


def test_canonical_json_golden_representation_and_hash() -> None:
    value = {
        "z": {"b": 1, "a": True, "number": 0.1},
        "a": "e\u0301",
    }

    assert dumps(value) == '{"a":"é","z":{"a":true,"b":1,"number":0.1}}'
    assert canonical_bytes(value) == '{"a":"é","z":{"a":true,"b":1,"number":0.1}}'.encode()
    assert sha256(value) == "d60c2ebb96527f19d08439149176aa90d0b77fa2b332345f44339a05de6275a2"


def test_canonical_json_normalizes_keys_and_values_to_nfc() -> None:
    assert dumps({"e\u0301": "e\u0301"}) == '{"é":"é"}'
    with pytest.raises(ValueError, match="collide after NFC"):
        dumps({"é": 1, "e\u0301": 2})


def test_canonical_json_loads_normalize_keys_and_values_to_nfc() -> None:
    assert loads('{"e\\u0301":"e\\u0301"}') == {"é": "é"}


@pytest.mark.parametrize(
    "value",
    ['{"key":1,"key":2}', '{"é":1,"e\\u0301":2}'],
)
def test_canonical_json_loads_reject_duplicate_and_normalization_collision_keys(
    value: str,
) -> None:
    with pytest.raises(ValueError, match="keys collide"):
        loads(value)


def test_canonical_json_loads_reject_non_finite_constants() -> None:
    with pytest.raises(ValueError, match="does not permit"):
        loads('{"value":NaN}')


def test_canonical_json_keeps_integer_boolean_and_float_types_distinct() -> None:
    assert dumps({"bool": True, "float": 1.0, "integer": 1}) == (
        '{"bool":true,"float":1.0,"integer":1}'
    )
    assert dumps({"negative_zero": -0.0}) == '{"negative_zero":-0.0}'


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_canonical_json_rejects_non_finite_floats(value: float) -> None:
    with pytest.raises(ValueError, match="NaN or infinity"):
        dumps({"value": value})


@pytest.mark.parametrize(
    "value",
    [
        {1: "non-string key"},
        {"value": {1, 2}},
        {"value": b"bytes"},
        {"value": datetime(2026, 12, 3)},
        {"value": Decimal("1.25")},
        {"value": (1, 2)},
    ],
)
def test_canonical_json_rejects_unsupported_values(value: object) -> None:
    with pytest.raises(TypeError):
        dumps(value)


def test_canonical_json_rejects_unpaired_surrogates() -> None:
    with pytest.raises(UnicodeEncodeError):
        dumps({"value": "\ud800"})
