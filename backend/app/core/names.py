from __future__ import annotations

import unicodedata

PROJECT_NAME_MIN_LENGTH = 1
PROJECT_NAME_MAX_LENGTH = 120


def normalize_project_name(value: str) -> str:
    if not isinstance(value, str):
        raise TypeError("Project names must be strings.")
    name = unicodedata.normalize("NFC", value.strip())
    if not PROJECT_NAME_MIN_LENGTH <= len(name) <= PROJECT_NAME_MAX_LENGTH:
        raise ValueError("Project name must contain 1 to 120 Unicode code points.")
    if any(unicodedata.category(character) == "Cc" for character in name):
        raise ValueError("Project name must not contain control characters.")
    return name


def project_name_key(name: str) -> str:
    normalized = normalize_project_name(name)
    decomposed = unicodedata.normalize("NFD", normalized)
    key = unicodedata.normalize("NFD", decomposed.casefold())
    if not key:
        raise ValueError("Project name comparison key must not be empty.")
    return key
