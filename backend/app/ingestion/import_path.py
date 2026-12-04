from __future__ import annotations

from collections.abc import Mapping
from os import PathLike
from pathlib import Path

from app.core.paths import resolve_allowed
from app.ingestion.models import ImportPathIn


def resolve_import_source(
    command: ImportPathIn,
    roots: Mapping[str, str | PathLike[str]],
    *,
    max_bytes: int,
) -> Path:
    return resolve_allowed(
        command.root_id,
        command.relative_path,
        roots,
        max_bytes=max_bytes,
    )
