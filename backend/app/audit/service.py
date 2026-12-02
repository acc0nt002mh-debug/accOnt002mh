from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.audit.models import AuditEvent
from app.audit.repository import AuditRepository
from app.core.actors import Actor, AuditAction
from app.core.canonical_json import canonical_bytes
from app.core.clock import Clock, SystemClock, utc_timestamp
from app.core.ids import new_ulid

_GENESIS_HASH = "0" * 64
_PROJECT_DETAIL_KEYS: dict[str, frozenset[str]] = {
    "project.created": frozenset({"project_id"}),
    "project.updated": frozenset({"project_id"}),
    "project.archived": frozenset({"project_id"}),
    "project.unarchived": frozenset({"project_id"}),
}
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


@dataclass(frozen=True, slots=True)
class ChainVerification:
    ok: bool
    first_bad_seq: int | None = None


def audit_digest(event: dict[str, Any], previous_hash: str | None) -> str:
    predecessor = previous_hash if previous_hash is not None else _GENESIS_HASH
    preimage = b"xadb.audit.v1\n" + predecessor.encode("ascii") + b"\n" + canonical_bytes(event)
    return hashlib.sha256(preimage).hexdigest()


def _validate_details(action: str, details: dict[str, Any] | None) -> dict[str, Any]:
    if action not in _PROJECT_DETAIL_KEYS:
        raise ValueError("Audit action is not allowed in Phase 1A.1.")
    values = {} if details is None else details
    if type(values) is not dict or not set(values).issubset(_PROJECT_DETAIL_KEYS[action]):
        raise ValueError("Audit details contain fields not allowed for this action.")
    for key, value in values.items():
        if key == "project_id" and (
            type(value) is not str or not _SAFE_ID.fullmatch(value) or len(value) > 256
        ):
            raise ValueError("Audit project details must contain safe IDs only.")
    canonical_bytes(values)
    return values


class AuditService:
    def __init__(
        self,
        *,
        clock: Clock | None = None,
        id_generator: Callable[[], str] = new_ulid,
        repository: AuditRepository | None = None,
    ) -> None:
        self.clock = clock or SystemClock()
        self.id_generator = id_generator
        self.repository = repository or AuditRepository()

    def append(
        self,
        connection: sqlite3.Connection,
        actor: Actor,
        action: AuditAction,
        object_type: str,
        object_id: str | None,
        *,
        project_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> AuditEvent:
        if not connection.in_transaction:
            raise RuntimeError("Audit append requires the caller's open transaction.")
        if actor.kind not in ("user", "agent", "system"):
            raise ValueError("Audit actor kind is invalid.")
        if actor.ref is not None and len(actor.ref) > 256:
            raise ValueError("Audit actor reference is too long.")
        if not object_type or len(object_type) > 128:
            raise ValueError("Audit object type is invalid.")
        checked_details = _validate_details(action, details)
        tip = self.repository.tip(connection)
        previous_hash = tip[1] if tip is not None else None
        sequence = tip[0] + 1 if tip is not None else 1
        event_values: dict[str, Any] = {
            "v": 1,
            "seq": sequence,
            "id": self.id_generator(),
            "ts": utc_timestamp(self.clock.now()),
            "actor_kind": actor.kind,
            "actor_ref": actor.ref,
            "action": action,
            "object_type": object_type,
            "object_id": object_id,
            "project_id": project_id,
            "details": checked_details,
        }
        digest = audit_digest(event_values, previous_hash)
        event = AuditEvent(
            seq=sequence,
            id=event_values["id"],
            ts=event_values["ts"],
            actor_kind=actor.kind,
            actor_ref=actor.ref,
            action=action,
            object_type=object_type,
            object_id=object_id,
            project_id=project_id,
            details=checked_details,
            prev_hash=previous_hash,
            hash=digest,
            hash_version=1,
        )
        self.repository.insert(connection, event)
        return event

    def verify_chain(self, connection: sqlite3.Connection) -> ChainVerification:
        previous_hash: str | None = None
        previous_seq = 0
        for row in self.repository.all(connection):
            sequence = int(row["seq"])
            if sequence <= 0 or sequence <= previous_seq:
                return ChainVerification(ok=False, first_bad_seq=sequence)
            if row["hash_version"] != 1:
                return ChainVerification(ok=False, first_bad_seq=sequence)
            if row["prev_hash"] != previous_hash:
                return ChainVerification(ok=False, first_bad_seq=sequence)
            try:
                details = json.loads(str(row["details"]))
                event_values: dict[str, Any] = {
                    "v": 1,
                    "seq": sequence,
                    "id": row["id"],
                    "ts": row["ts"],
                    "actor_kind": row["actor_kind"],
                    "actor_ref": row["actor_ref"],
                    "action": row["action"],
                    "object_type": row["object_type"],
                    "object_id": row["object_id"],
                    "project_id": row["project_id"],
                    "details": details,
                }
                expected = audit_digest(event_values, previous_hash)
            except (TypeError, ValueError, json.JSONDecodeError):
                return ChainVerification(ok=False, first_bad_seq=sequence)
            if expected != row["hash"]:
                return ChainVerification(ok=False, first_bad_seq=sequence)
            previous_hash = str(row["hash"])
            previous_seq = sequence
        return ChainVerification(ok=True)
