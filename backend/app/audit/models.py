from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from app.core.actors import ActorKind


class AuditEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    seq: int
    id: str
    ts: str
    actor_kind: ActorKind
    actor_ref: str | None
    action: str
    object_type: str
    object_id: str | None
    project_id: str | None
    details: Any
    prev_hash: str | None
    hash: str
    hash_version: int = 1
