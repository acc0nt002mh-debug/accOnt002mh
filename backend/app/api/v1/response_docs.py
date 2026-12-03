from __future__ import annotations

from typing import Any

from app.core.errors import Problem

COMMON_RESPONSE_HEADERS: dict[str, dict[str, Any]] = {
    "X-API-Version": {
        "description": "API major version.",
        "schema": {"type": "string", "enum": ["1"]},
    },
    "X-Request-ID": {
        "description": "ULID identifying this request.",
        "schema": {"type": "string", "pattern": "^[0-7][0-9A-HJKMNP-TV-Z]{25}$"},
    },
}

IDEMPOTENT_REPLAY_HEADER: dict[str, dict[str, Any]] = {
    "Idempotent-Replay": {
        "description": "Present with value true when a stored creation response is replayed.",
        "schema": {"type": "string", "enum": ["true"]},
    }
}


def problem_responses(
    definitions: dict[int, str],
) -> dict[int | str, dict[str, Any]]:
    return {
        status_code: {
            "model": Problem,
            "description": description,
            "content": {
                "application/problem+json": {"schema": {"$ref": "#/components/schemas/Problem"}}
            },
            "headers": COMMON_RESPONSE_HEADERS,
        }
        for status_code, description in definitions.items()
    }


def success_response(
    description: str,
    *,
    extra_headers: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    headers = dict(COMMON_RESPONSE_HEADERS)
    if extra_headers:
        headers.update(extra_headers)
    return {"description": description, "headers": headers}
