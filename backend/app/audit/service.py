from __future__ import annotations

import hashlib
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.audit.models import AuditEvent
from app.audit.repository import AuditRepository
from app.core.actors import Actor, AuditAction
from app.core.canonical_json import canonical_bytes, loads
from app.core.clock import Clock, SystemClock, utc_timestamp
from app.core.ids import new_ulid

_GENESIS_HASH = "0" * 64
_AUDIT_PAYLOAD_FIELDS = frozenset(
    {
        "seq",
        "id",
        "ts",
        "actor_kind",
        "actor_ref",
        "action",
        "object_type",
        "object_id",
        "project_id",
        "details",
    }
)
_HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_AUDIT_DETAIL_KEYS: dict[str, frozenset[str]] = {
    "project.created": frozenset({"project_id"}),
    "project.updated": frozenset({"project_id"}),
    "project.archived": frozenset({"project_id"}),
    "project.unarchived": frozenset({"project_id"}),
    "source.receive_started": frozenset({"source_id"}),
    "source.stored": frozenset(
        {"source_id", "sha256", "size_bytes", "detected_format", "duplicate_of"}
    ),
    "source.failed": frozenset({"source_id", "code"}),
    "dataset_version.deleted": frozenset({"deletion_operation_id", "counts"}),
}
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_SAFE_CODE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_SOURCE_FORMATS = frozenset({"csv", "tsv", "ndjson", "parquet", "xlsx", "unknown"})


@dataclass(frozen=True, slots=True)
class ChainVerification:
    ok: bool
    first_bad_seq: int | None = None


def audit_digest(event: dict[str, Any], previous_hash_hex: str) -> str:
    if set(event) != _AUDIT_PAYLOAD_FIELDS:
        raise ValueError("Audit v1 payload fields are invalid.")
    if type(event["object_id"]) is not str:
        raise ValueError("Audit v1 object_id must be a string.")
    if not _HASH_PATTERN.fullmatch(previous_hash_hex):
        raise ValueError("Audit predecessor hash must be 64 lowercase hexadecimal characters.")
    preimage = (
        b"XADB-AUDIT-v1\n" + bytes.fromhex(previous_hash_hex) + b"\n" + canonical_bytes(event)
    )
    return hashlib.sha256(preimage).hexdigest()


def _validate_details(action: str, details: dict[str, Any] | None) -> dict[str, Any]:
    if action not in _AUDIT_DETAIL_KEYS:
        raise ValueError("Audit action is not allowed.")
    values = {} if details is None else details
    if type(values) is not dict or not set(values).issubset(_AUDIT_DETAIL_KEYS[action]):
        raise ValueError("Audit details contain fields not allowed for this action.")
    for key, value in values.items():
        if (
            key in {"project_id", "source_id", "duplicate_of"}
            and value is not None
            and (type(value) is not str or not _SAFE_ID.fullmatch(value) or len(value) > 256)
        ):
            raise ValueError("Audit details must contain safe IDs only.")
        if key == "sha256" and (type(value) is not str or not _HASH_PATTERN.fullmatch(value)):
            raise ValueError("Audit source details must contain a valid SHA-256 digest.")
        if key == "size_bytes" and (type(value) is not int or value < 0):
            raise ValueError("Audit source sizes must be non-negative integers.")
        if key == "detected_format" and (type(value) is not str or value not in _SOURCE_FORMATS):
            raise ValueError("Audit source format is invalid.")
        if key == "code" and (type(value) is not str or not _SAFE_CODE.fullmatch(value)):
            raise ValueError("Audit failure codes must be safe identifiers.")
        if key == "deletion_operation_id" and (
            type(value) is not str or not _SAFE_ID.fullmatch(value) or len(value) != 26
        ):
            raise ValueError("Audit deletion details must contain a safe operation ID.")
        if key == "counts":
            if type(value) is not dict or set(value) != {
                "jobs",
                "job_events",
                "profiles",
                "contexts",
                "artifacts",
                "owned_files",
            }:
                raise ValueError("Audit deletion counts are invalid.")
            if any(type(count) is not int or count < 0 for count in value.values()):
                raise ValueError("Audit deletion counts are invalid.")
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
        object_id: str,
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
        if type(object_id) is not str:
            raise ValueError("Audit object ID is required.")
        if not object_type or len(object_type) > 128:
            raise ValueError("Audit object type is invalid.")
        checked_details = _validate_details(action, details)
        if action.startswith("project."):
            if object_type != "project" or project_id != object_id:
                raise ValueError("Project audit events must identify their project object.")
        elif action == "dataset_version.deleted":
            if object_type != "dataset_version" or project_id is None:
                raise ValueError("Dataset Version audit events must identify their Project.")
        else:
            if (
                object_type != "source_file"
                or project_id is None
                or checked_details.get("source_id") != object_id
            ):
                raise ValueError("Source audit events must identify their source and project.")
        tip = self.repository.tip(connection)
        previous_hash = tip[1] if tip is not None else _GENESIS_HASH
        sequence = tip[0] + 1 if tip is not None else 1
        event_values: dict[str, Any] = {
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
        previous_hash = _GENESIS_HASH
        expected_seq = 1
        for row in self.repository.all(connection):
            raw_sequence = row["seq"]
            if type(raw_sequence) is not int or raw_sequence != expected_seq:
                bad_sequence = raw_sequence if type(raw_sequence) is int else expected_seq
                return ChainVerification(ok=False, first_bad_seq=bad_sequence)
            sequence = raw_sequence
            if type(row["hash_version"]) is not int or row["hash_version"] != 1:
                return ChainVerification(ok=False, first_bad_seq=sequence)
            if (
                type(row["id"]) is not str
                or type(row["ts"]) is not str
                or type(row["actor_kind"]) is not str
                or (row["actor_ref"] is not None and type(row["actor_ref"]) is not str)
                or type(row["action"]) is not str
                or type(row["object_type"]) is not str
                or type(row["object_id"]) is not str
                or (row["project_id"] is not None and type(row["project_id"]) is not str)
                or type(row["prev_hash"]) is not str
                or type(row["hash"]) is not str
                or row["actor_kind"] not in ("user", "agent", "system")
                or row["action"] not in _AUDIT_DETAIL_KEYS
                or row["object_type"]
                != (
                    "project"
                    if str(row["action"]).startswith("project.")
                    else "dataset_version"
                    if row["action"] == "dataset_version.deleted"
                    else "source_file"
                )
            ):
                return ChainVerification(ok=False, first_bad_seq=sequence)
            if row["prev_hash"] != previous_hash:
                return ChainVerification(ok=False, first_bad_seq=sequence)
            if not _HASH_PATTERN.fullmatch(row["hash"]):
                return ChainVerification(ok=False, first_bad_seq=sequence)
            timestamp = row["ts"]
            if not timestamp.endswith("Z"):
                return ChainVerification(ok=False, first_bad_seq=sequence)
            try:
                datetime.fromisoformat(timestamp[:-1] + "+00:00")
                details = loads(str(row["details"]))
                if type(details) is not dict:
                    return ChainVerification(ok=False, first_bad_seq=sequence)
                _validate_details(str(row["action"]), details)
                if str(row["action"]).startswith("project."):
                    if row["project_id"] != row["object_id"]:
                        return ChainVerification(ok=False, first_bad_seq=sequence)
                elif row["action"] == "dataset_version.deleted":
                    if row["project_id"] is None or "deletion_operation_id" not in details:
                        return ChainVerification(ok=False, first_bad_seq=sequence)
                elif row["project_id"] is None or details.get("source_id") != row["object_id"]:
                    return ChainVerification(ok=False, first_bad_seq=sequence)
                event_values: dict[str, Any] = {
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
            except (TypeError, ValueError):
                return ChainVerification(ok=False, first_bad_seq=sequence)
            if expected != row["hash"]:
                return ChainVerification(ok=False, first_bad_seq=sequence)
            previous_hash = str(row["hash"])
            expected_seq += 1
        return ChainVerification(ok=True)
