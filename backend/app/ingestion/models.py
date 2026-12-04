from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

SourceStatus = Literal["receiving", "stored", "failed"]
SourceIntegrityStatus = Literal["unverified", "ok", "mismatch"]
SourceFormat = Literal["csv", "tsv", "ndjson", "parquet", "xlsx", "unknown"]
SourceOrigin = Literal["upload", "local_path"]
SourceSortField = Literal["created_at", "original_name", "size_bytes"]
SortDirection = Literal["asc", "desc"]
SourceId = Annotated[str, StringConstraints(pattern=r"^[0-9A-HJKMNP-TV-Z]{26}$")]


class SourceModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ImportPathIn(SourceModel):
    root_id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    relative_path: str = Field(min_length=1, max_length=4096)


class SourceOut(SourceModel):
    id: SourceId
    project_id: SourceId
    original_name: str
    size_bytes: int | None = Field(default=None, ge=0)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    detected_format: SourceFormat
    imported_via: SourceOrigin
    status: SourceStatus
    integrity_status: SourceIntegrityStatus
    verified_at: str | None
    duplicate_of: SourceId | None
    created_at: str


class SourceSort(SourceModel):
    field: SourceSortField
    direction: SortDirection


class SourcePageQuery(SourceModel):
    sort: SourceSort = Field(
        default_factory=lambda: SourceSort(field="created_at", direction="desc")
    )
    limit: int = Field(default=50, ge=1, le=200)
    cursor: str | None = None


class SourcePage(SourceModel):
    items: tuple[SourceOut, ...]
    next_cursor: str | None
    limit: int
