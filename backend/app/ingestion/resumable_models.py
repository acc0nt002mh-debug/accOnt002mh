from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

UploadSessionState = Literal["active", "finalizing", "completed", "cancelled", "failed", "expired"]


class UploadModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class UploadSessionCreateIn(UploadModel):
    original_name: str = Field(min_length=1, max_length=200)
    expected_size_bytes: int = Field(gt=0)
    expected_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class UploadChunkOut(UploadModel):
    index: int = Field(ge=0)
    size_bytes: int = Field(gt=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class UploadSessionOut(UploadModel):
    id: str
    project_id: str
    source_id: str
    job_id: str | None
    original_name: str
    expected_size_bytes: int = Field(gt=0)
    expected_sha256: str | None
    chunk_size_bytes: int = Field(gt=0)
    chunk_count: int = Field(gt=0)
    received_bytes: int = Field(ge=0)
    received_chunks: tuple[UploadChunkOut, ...]
    state: UploadSessionState
    expires_at: str
    created_at: str
    updated_at: str


class UploadSessionCreateResult(UploadModel):
    session: UploadSessionOut
    replay: bool
