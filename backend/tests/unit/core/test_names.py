from __future__ import annotations

import unicodedata

import pytest

from app.core.names import normalize_project_name, project_name_key


def test_project_name_is_trimmed_then_normalized_to_nfc() -> None:
    assert normalize_project_name("  e\u0301  ") == "é"


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("Straße", "STRASSE"),
        ("strasse", "Strasse"),
        ("é", "e\u0301"),
        ("É", "é"),
        ("İstanbul", "i\u0307stanbul"),
        ("ΣΊΣΥΦΟΣ", "σίσυφος"),
    ],
)
def test_project_comparison_key_uses_unicode_canonical_caseless_matching(
    left: str,
    right: str,
) -> None:
    assert project_name_key(left) == project_name_key(right)


def test_project_comparison_key_does_not_apply_compatibility_normalization() -> None:
    assert project_name_key("ｆｕｌｌ") != project_name_key("full")


def test_project_comparison_key_is_nfc_after_casefold() -> None:
    expected = unicodedata.normalize(
        "NFC",
        unicodedata.normalize("NFC", "Straße").casefold(),
    )

    assert project_name_key("Straße") == expected
    assert unicodedata.is_normalized("NFC", project_name_key("Straße"))


def test_project_name_length_uses_code_points_after_nfc() -> None:
    assert len(normalize_project_name("a" * 119 + "e\u0301")) == 120
    with pytest.raises(ValueError):
        normalize_project_name("a" * 121)
    with pytest.raises(ValueError):
        normalize_project_name(" \t\n ")


@pytest.mark.parametrize("value", ["has\x00null", "has\x1fcontrol", "has\x7fdelete"])
def test_project_name_rejects_control_characters(value: str) -> None:
    with pytest.raises(ValueError, match="control"):
        normalize_project_name(value)
