from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ActorKind = Literal["user", "agent", "system"]
AuditAction = Literal[
    "project.created",
    "project.updated",
    "project.archived",
    "project.unarchived",
    "source.receive_started",
    "source.stored",
    "source.failed",
    "dataset_version.deleted",
]


@dataclass(frozen=True, slots=True)
class Actor:
    kind: ActorKind = "user"
    ref: str | None = None
