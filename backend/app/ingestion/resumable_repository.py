from __future__ import annotations

import sqlite3
from typing import Any, cast

from app.ingestion.resumable_models import UploadChunkOut, UploadSessionOut, UploadSessionState


class UploadSessionRepository:
    def get_idempotent(
        self,
        connection: sqlite3.Connection,
        *,
        key: str,
        path: str,
    ) -> sqlite3.Row | None:
        return cast(
            sqlite3.Row | None,
            connection.execute(
                """SELECT * FROM upload_sessions WHERE idempotency_key = ?
                   AND idempotency_method = 'POST' AND idempotency_path = ?""",
                (key, path),
            ).fetchone(),
        )

    def release_expired_idempotency(self, connection: sqlite3.Connection, session_id: str) -> None:
        connection.execute(
            """UPDATE upload_sessions SET idempotency_key = NULL,
               idempotency_method = NULL, idempotency_path = NULL WHERE id = ?""",
            (session_id,),
        )

    def insert(
        self,
        connection: sqlite3.Connection,
        *,
        session_id: str,
        project_id: str,
        source_id: str,
        original_name: str,
        expected_size_bytes: int,
        expected_sha256: str | None,
        chunk_size_bytes: int,
        chunk_count: int,
        idempotency_key: str,
        idempotency_path: str,
        request_hash: str,
        idempotency_expires_at: str,
        expires_at: str,
        created_at: str,
    ) -> None:
        connection.execute(
            """INSERT INTO upload_sessions(
                id, project_id, source_id, original_name, expected_size_bytes,
                expected_sha256, chunk_size_bytes, chunk_count, state,
                idempotency_key, idempotency_method, idempotency_path, request_hash,
                idempotency_expires_at, expires_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, 'POST', ?, ?, ?, ?, ?, ?)""",
            (
                session_id,
                project_id,
                source_id,
                original_name,
                expected_size_bytes,
                expected_sha256,
                chunk_size_bytes,
                chunk_count,
                idempotency_key,
                idempotency_path,
                request_hash,
                idempotency_expires_at,
                expires_at,
                created_at,
                created_at,
            ),
        )

    def get(
        self, connection: sqlite3.Connection, project_id: str, session_id: str
    ) -> sqlite3.Row | None:
        return cast(
            sqlite3.Row | None,
            connection.execute(
                "SELECT * FROM upload_sessions WHERE project_id = ? AND id = ?",
                (project_id, session_id),
            ).fetchone(),
        )

    def get_by_job(
        self, connection: sqlite3.Connection, project_id: str, job_id: str
    ) -> sqlite3.Row | None:
        return cast(
            sqlite3.Row | None,
            connection.execute(
                "SELECT * FROM upload_sessions WHERE project_id = ? AND job_id = ?",
                (project_id, job_id),
            ).fetchone(),
        )

    def chunks(
        self, connection: sqlite3.Connection, project_id: str, session_id: str
    ) -> tuple[sqlite3.Row, ...]:
        return cast(
            tuple[sqlite3.Row, ...],
            connection.execute(
                """SELECT chunk_index, size_bytes, sha256, stored_rel_path
                   FROM upload_chunks WHERE project_id = ? AND session_id = ?
                   ORDER BY chunk_index""",
                (project_id, session_id),
            ).fetchall(),
        )

    def insert_chunk(
        self,
        connection: sqlite3.Connection,
        *,
        project_id: str,
        session_id: str,
        chunk_index: int,
        size_bytes: int,
        sha256: str,
        stored_rel_path: str,
        created_at: str,
    ) -> None:
        connection.execute(
            """INSERT INTO upload_chunks(
                project_id, session_id, chunk_index, size_bytes, sha256, stored_rel_path, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (project_id, session_id, chunk_index, size_bytes, sha256, stored_rel_path, created_at),
        )

    def set_state(
        self,
        connection: sqlite3.Connection,
        *,
        project_id: str,
        session_id: str,
        state: UploadSessionState,
        updated_at: str,
        job_id: str | None = None,
    ) -> None:
        if job_id is None:
            connection.execute(
                "UPDATE upload_sessions SET state = ?, updated_at = ? "
                "WHERE project_id = ? AND id = ?",
                (state, updated_at, project_id, session_id),
            )
        else:
            connection.execute(
                """UPDATE upload_sessions SET state = ?, job_id = ?, updated_at = ?
                   WHERE project_id = ? AND id = ?""",
                (state, job_id, updated_at, project_id, session_id),
            )

    def clear_chunk_paths(
        self, connection: sqlite3.Connection, project_id: str, session_id: str
    ) -> None:
        connection.execute(
            "UPDATE upload_chunks SET stored_rel_path = NULL "
            "WHERE project_id = ? AND session_id = ?",
            (project_id, session_id),
        )

    def expired(self, connection: sqlite3.Connection, now: str) -> tuple[sqlite3.Row, ...]:
        return cast(
            tuple[sqlite3.Row, ...],
            connection.execute(
                """SELECT id, project_id, source_id FROM upload_sessions
                   WHERE state = 'active' AND expires_at <= ? ORDER BY expires_at""",
                (now,),
            ).fetchall(),
        )

    def terminal(self, connection: sqlite3.Connection) -> tuple[sqlite3.Row, ...]:
        return cast(
            tuple[sqlite3.Row, ...],
            connection.execute(
                """SELECT project_id, id FROM upload_sessions
                   WHERE state IN ('completed', 'cancelled', 'failed', 'expired')
                   ORDER BY updated_at"""
            ).fetchall(),
        )

    def output(self, connection: sqlite3.Connection, row: sqlite3.Row) -> UploadSessionOut:
        chunks = self.chunks(connection, str(row["project_id"]), str(row["id"]))
        received = tuple(
            UploadChunkOut(
                index=int(chunk["chunk_index"]),
                size_bytes=int(chunk["size_bytes"]),
                sha256=str(chunk["sha256"]),
            )
            for chunk in chunks
        )
        return UploadSessionOut(
            id=str(row["id"]),
            project_id=str(row["project_id"]),
            source_id=str(row["source_id"]),
            job_id=None if row["job_id"] is None else str(row["job_id"]),
            original_name=str(row["original_name"]),
            expected_size_bytes=int(row["expected_size_bytes"]),
            expected_sha256=(
                None if row["expected_sha256"] is None else str(row["expected_sha256"])
            ),
            chunk_size_bytes=int(row["chunk_size_bytes"]),
            chunk_count=int(row["chunk_count"]),
            received_bytes=sum(item.size_bytes for item in received),
            received_chunks=received,
            state=cast(UploadSessionState, str(row["state"])),
            expires_at=str(row["expires_at"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )


def public_chunk(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "index": int(row["chunk_index"]),
        "size_bytes": int(row["size_bytes"]),
        "sha256": str(row["sha256"]),
    }
