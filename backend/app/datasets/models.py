from __future__ import annotations

import unicodedata
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

LogicalType = str


class DatasetModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ColumnSchema(DatasetModel):
    position: int = Field(ge=0)
    column_id: str
    name: str
    logical_type: str = Field(min_length=1, max_length=128)
    null_count: int = Field(ge=0)
    empty_string_count: int = Field(ge=0)
    type_conflict_count: int = Field(ge=0)
    inference: Literal[
        "full_data_census",
        "identifier_preserved",
        "text_fallback",
        "preserved_parquet_schema",
    ]


class DatasetSummary(DatasetModel):
    id: str
    project_id: str
    name: str
    description: str | None
    created_at: str
    version_count: int = Field(ge=0)


class DatasetCreateIn(DatasetModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = unicodedata.normalize("NFC", value.strip())
        if not normalized or any(unicodedata.category(char).startswith("C") for char in normalized):
            raise ValueError("Dataset name must contain printable text.")
        return normalized

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = unicodedata.normalize("NFC", value.strip())
        return normalized or None


class DatasetVersion(DatasetModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)
    id: str
    project_id: str
    dataset_id: str
    source_id: str
    version_number: int = Field(ge=1)
    row_count: int = Field(ge=0)
    column_count: int = Field(ge=1)
    source_sha256: str
    raw_text_artifact_id: str | None
    parquet_artifact_id: str
    parquet_sha256: str
    parquet_size_bytes: int = Field(ge=0)
    columns: tuple[ColumnSchema, ...] = Field(alias="schema")
    conversion_manifest: dict[str, Any]
    created_at: str


class DatasetVersionDetail(DatasetModel):
    version: DatasetVersion
    profile: dict[str, Any]


class ConversionOutput(DatasetModel):
    dataset_id: str
    dataset_version_id: str
    artifact_id: str
    row_count: int = Field(ge=0)
    schema_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
