from __future__ import annotations

import base64
import binascii
import hashlib
import re
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, cast

from app.core.canonical_json import canonical_bytes, loads
from app.core.errors import DomainError
from app.ingestion.models import (
    SourceFormat,
    SourceOrigin,
    SourceOut,
    SourcePageQuery,
    SourceSortField,
    SourceStatus,
)

_SORT_COLUMNS = {
    "created_at": "created_at",
    "original_name": "original_name",
    "size_bytes": "COALESCE(size_bytes, -1)",
}
_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
_HASH_PATTERN = re.compile(r"^[0-9a-f]{16}$")
_MAX_TOKEN_LENGTH = 4096


@dataclass(frozen=True, slots=True)
class SourceCursorPosition:
    sort_value: str | int
    last_id: str


def _order_fingerprint(field: SourceSortField, direction: str) -> str:
    return hashlib.sha256(f"{field}:{direction},id:asc".encode("ascii")).hexdigest()[:16]


def encode_source_cursor(
    *,
    sort_value: str | int,
    last_id: str,
    project_id: str,
    field: SourceSortField,
    direction: Literal["asc", "desc"],
) -> str:
    payload = {
        "v": 1,
        "k": [sort_value, last_id],
        "o": _order_fingerprint(field, direction),
        "s": f"sources:{project_id}",
    }
    return base64.urlsafe_b64encode(canonical_bytes(payload)).rstrip(b"=").decode("ascii")


def decode_source_cursor(
    token: str,
    *,
    project_id: str,
    field: SourceSortField,
    direction: Literal["asc", "desc"],
) -> SourceCursorPosition:
    try:
        if (
            not isinstance(token, str)
            or not token
            or len(token) > _MAX_TOKEN_LENGTH
            or not _TOKEN_PATTERN.fullmatch(token)
        ):
            raise ValueError("Invalid cursor token.")
        encoded = token.encode("ascii")
        raw = base64.b64decode(
            encoded + b"=" * ((4 - len(encoded) % 4) % 4), altchars=b"-_", validate=True
        )
        if base64.urlsafe_b64encode(raw).rstrip(b"=") != encoded:
            raise ValueError("Non-canonical cursor token.")
        payload = loads(raw.decode("utf-8"))
        if type(payload) is not dict or set(payload) != {"v", "k", "o", "s"}:
            raise ValueError("Unexpected cursor fields.")
        if type(payload["v"]) is not int or payload["v"] != 1:
            raise ValueError("Unsupported cursor version.")
        values = payload["k"]
        expected_value_type = int if field == "size_bytes" else str
        if (
            type(values) is not list
            or len(values) != 2
            or type(values[0]) is not expected_value_type
            or type(values[1]) is not str
        ):
            raise ValueError("Invalid cursor position.")
        expected_order = _order_fingerprint(field, direction)
        if type(payload["o"]) is not str or not _HASH_PATTERN.fullmatch(payload["o"]):
            raise ValueError("Invalid cursor ordering.")
        if payload["o"] != expected_order or payload["s"] != f"sources:{project_id}":
            raise ValueError("Cursor scope or ordering does not match.")
        return SourceCursorPosition(sort_value=values[0], last_id=values[1])
    except (ValueError, TypeError, UnicodeDecodeError, binascii.Error):
        raise DomainError(
            "CURSOR_INVALID",
            "The cursor is invalid for this source list.",
            status_code=400,
        ) from None


class SourceRepository:
    def has_active_work(self, connection: sqlite3.Connection, project_id: str) -> bool:
        row = connection.execute(
            "SELECT 1 FROM source_files WHERE project_id = ? AND status = 'receiving' LIMIT 1",
            (project_id,),
        ).fetchone()
        return row is not None

    def insert_receiving(
        self,
        connection: sqlite3.Connection,
        *,
        source_id: str,
        project_id: str,
        original_name: str,
        imported_via: SourceOrigin,
        created_at: str,
    ) -> None:
        connection.execute(
            """
            INSERT INTO source_files (
                id, project_id, original_name, stored_rel_path, size_bytes, sha256,
                detected_format, imported_via, status, integrity_status, verified_at,
                duplicate_of, created_at
            ) VALUES (
                ?, ?, ?, NULL, NULL, NULL, 'unknown', ?, 'receiving', 'unverified', NULL, NULL, ?
            )
            """,
            (source_id, project_id, original_name, imported_via, created_at),
        )

    def mark_stored(
        self,
        connection: sqlite3.Connection,
        *,
        source_id: str,
        stored_rel_path: str,
        size_bytes: int,
        sha256: str,
        detected_format: SourceFormat,
        duplicate_of: str | None,
    ) -> None:
        cursor = connection.execute(
            """
            UPDATE source_files
            SET stored_rel_path = ?, size_bytes = ?, sha256 = ?, detected_format = ?,
                status = 'stored', duplicate_of = ?
            WHERE id = ? AND status = 'receiving'
            """,
            (stored_rel_path, size_bytes, sha256, detected_format, duplicate_of, source_id),
        )
        if cursor.rowcount != 1:
            raise RuntimeError("The source is no longer receiving.")

    def mark_failed(self, connection: sqlite3.Connection, source_id: str, project_id: str) -> bool:
        cursor = connection.execute(
            """
            UPDATE source_files SET status = 'failed'
            WHERE id = ? AND project_id = ? AND status = 'receiving'
            """,
            (source_id, project_id),
        )
        return cursor.rowcount == 1

    def get(self, connection: sqlite3.Connection, source_id: str) -> sqlite3.Row | None:
        return cast(
            sqlite3.Row | None,
            connection.execute("SELECT * FROM source_files WHERE id = ?", (source_id,)).fetchone(),
        )

    def get_for_project(
        self, connection: sqlite3.Connection, source_id: str, project_id: str
    ) -> sqlite3.Row | None:
        return cast(
            sqlite3.Row | None,
            connection.execute(
                "SELECT * FROM source_files WHERE id = ? AND project_id = ?",
                (source_id, project_id),
            ).fetchone(),
        )

    def stored_by_hash(
        self, connection: sqlite3.Connection, project_id: str, sha256: str
    ) -> sqlite3.Row | None:
        return cast(
            sqlite3.Row | None,
            connection.execute(
                """
                SELECT * FROM source_files
                WHERE project_id = ? AND sha256 = ? AND status = 'stored'
                ORDER BY created_at ASC, id ASC LIMIT 1
                """,
                (project_id, sha256),
            ).fetchone(),
        )

    def stored_path_is_referenced(
        self, connection: sqlite3.Connection, stored_rel_path: str
    ) -> bool:
        row = connection.execute(
            "SELECT 1 FROM source_files WHERE stored_rel_path = ? LIMIT 1",
            (stored_rel_path,),
        ).fetchone()
        return row is not None

    def receiving(self, connection: sqlite3.Connection) -> Sequence[sqlite3.Row]:
        return connection.execute(
            "SELECT * FROM source_files WHERE status = 'receiving' ORDER BY created_at, id"
        ).fetchall()

    def count_stored(self, connection: sqlite3.Connection, project_id: str) -> int:
        row = connection.execute(
            "SELECT COUNT(*) AS count FROM source_files WHERE project_id = ? AND status = 'stored'",
            (project_id,),
        ).fetchone()
        return int(row["count"])

    def workflow_counts(self, connection: sqlite3.Connection, project_id: str) -> dict[str, int]:
        row = connection.execute(
            """
            SELECT COUNT(*) AS sources,
                   SUM(CASE WHEN s.status = 'receiving' THEN 1 ELSE 0 END) AS receiving,
                   SUM(CASE WHEN s.status = 'stored' THEN 1 ELSE 0 END) AS stored,
                   SUM(CASE WHEN s.status = 'failed' AND COALESCE(upload_job.state, '')
                            <> 'cancelled' THEN 1 ELSE 0 END) AS failed,
                   SUM(CASE WHEN s.status = 'failed' AND upload_job.state = 'cancelled'
                            THEN 1 ELSE 0 END) AS cancelled,
                   SUM(CASE WHEN s.integrity_status = 'mismatch' THEN 1 ELSE 0 END)
                       AS integrity_mismatch
            FROM source_files AS s
            LEFT JOIN jobs AS upload_job ON upload_job.id = (
                SELECT latest.id FROM jobs AS latest
                WHERE latest.project_id = s.project_id AND latest.source_id = s.id
                  AND latest.kind = 'source_upload'
                ORDER BY latest.created_at DESC, latest.id DESC LIMIT 1
            )
            WHERE s.project_id = ?
            """,
            (project_id,),
        ).fetchone()
        return {
            key: int(row[key] or 0)
            for key in (
                "sources",
                "receiving",
                "stored",
                "failed",
                "cancelled",
                "integrity_mismatch",
            )
        }

    def workflow_source_details(
        self,
        connection: sqlite3.Connection,
        project_id: str,
        limit: int,
    ) -> tuple[sqlite3.Row, ...]:
        rows = connection.execute(
            """SELECT s.id, s.original_name, s.status, s.integrity_status,
                      s.duplicate_of, s.created_at,
                      j.id AS upload_job_id, j.state AS upload_job_state,
                      j.progress_json AS upload_progress_json,
                      j.error_code AS upload_error_code,
                      (SELECT e.payload_json FROM job_events AS e
                       WHERE e.job_id = j.id AND e.event_type = 'job.failed'
                       ORDER BY e.event_no DESC LIMIT 1) AS upload_failure_payload_json,
                      (SELECT e.payload_json FROM job_events AS e
                       WHERE e.job_id = j.id AND e.event_type IN
                             ('job.started', 'job.recovered', 'job.progress')
                       ORDER BY e.event_no DESC LIMIT 1) AS upload_phase_payload_json
               FROM source_files AS s
               LEFT JOIN jobs AS j ON j.id = (
                   SELECT latest.id FROM jobs AS latest
                   WHERE latest.project_id = s.project_id AND latest.source_id = s.id
                     AND latest.kind = 'source_upload'
                   ORDER BY latest.created_at DESC, latest.id DESC LIMIT 1
               )
               WHERE s.project_id = ?
               ORDER BY s.created_at DESC, s.id DESC
               LIMIT ?""",
            (project_id, limit),
        ).fetchall()
        return tuple(rows)

    def list_page(
        self,
        connection: sqlite3.Connection,
        *,
        project_id: str,
        query: SourcePageQuery,
        position: SourceCursorPosition | None,
    ) -> Sequence[sqlite3.Row]:
        field = query.sort.field
        direction = query.sort.direction
        order_expression = _SORT_COLUMNS.get(field)
        if order_expression is None:
            raise ValueError("Source sort field is invalid.")
        comparison = "<" if direction == "desc" else ">"
        sql = "SELECT * FROM source_files WHERE project_id = ?"
        parameters: list[str | int] = [project_id]
        if position is not None:
            sql += (
                f" AND ({order_expression} {comparison} ? OR ({order_expression} = ? AND id > ?))"
            )
            parameters.extend((position.sort_value, position.sort_value, position.last_id))
        sql += f" ORDER BY {order_expression} {direction}, id ASC LIMIT ?"
        parameters.append(query.limit + 1)
        return connection.execute(sql, parameters).fetchall()


def source_out(row: sqlite3.Row) -> SourceOut:
    values: dict[str, Any] = {
        "id": row["id"],
        "project_id": row["project_id"],
        "original_name": row["original_name"],
        "size_bytes": row["size_bytes"],
        "sha256": row["sha256"],
        "detected_format": row["detected_format"],
        "imported_via": row["imported_via"],
        "status": cast(SourceStatus, row["status"]),
        "integrity_status": row["integrity_status"],
        "verified_at": row["verified_at"],
        "duplicate_of": row["duplicate_of"],
        "created_at": row["created_at"],
    }
    return SourceOut.model_validate(values)
