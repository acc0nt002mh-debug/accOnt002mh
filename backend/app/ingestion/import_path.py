from __future__ import annotations

from collections.abc import Mapping
from contextlib import AbstractContextManager
from os import PathLike

from app.core.paths import OpenedAllowedFile, open_allowed_file
from app.ingestion.models import ImportPathIn


def resolve_import_source(
    command: ImportPathIn,
    roots: Mapping[str, str | PathLike[str]],
    *,
    max_bytes: int,
) -> AbstractContextManager[OpenedAllowedFile]:
    return open_allowed_file(
        command.root_id,
        command.relative_path,
        roots,
        max_bytes=max_bytes,
    )
