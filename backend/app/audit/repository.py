from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from typing import Any

from app.audit.models import AuditEvent
from app.core.canonical_json import dumps


class AuditRepository:
    def tip(self, connection: sqlite3.Connection) -> tuple[int, str] | None:
        row = connection.execute(
            "SELECT seq, hash FROM audit_events ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        return None if row is None else (int(row["seq"]), str(row["hash"]))

    def insert(self, connection: sqlite3.Connection, event: AuditEvent) -> None:
        connection.execute(
            """
            INSERT INTO audit_events (
                seq, id, ts, actor_kind, actor_ref, action, object_type,
                object_id, project_id, details, prev_hash, hash, hash_version
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event.seq,
                event.id,
                event.ts,
                event.actor_kind,
                event.actor_ref,
                event.action,
                event.object_type,
                event.object_id,
                event.project_id,
                dumps(event.details),
                event.prev_hash,
                event.hash,
                event.hash_version,
            ),
        )

    def all(self, connection: sqlite3.Connection) -> Sequence[sqlite3.Row]:
        return connection.execute(
            """
            SELECT seq, id, ts, actor_kind, actor_ref, action, object_type,
                   object_id, project_id, details, prev_hash, hash, hash_version
            FROM audit_events
            ORDER BY seq
            """
        ).fetchall()

    def get(self, connection: sqlite3.Connection, seq: int) -> AuditEvent | None:
        row = connection.execute(
            """
            SELECT seq, id, ts, actor_kind, actor_ref, action, object_type,
                   object_id, project_id, details, prev_hash, hash, hash_version
            FROM audit_events WHERE seq = ?
            """,
            (seq,),
        ).fetchone()
        if row is None:
            return None
        return self.to_model(row)

    @staticmethod
    def to_model(row: sqlite3.Row) -> AuditEvent:
        values: dict[str, Any] = dict(row)
        values["details"] = json.loads(str(values["details"]))
        return AuditEvent.model_validate(values)
