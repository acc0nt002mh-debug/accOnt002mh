from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from typing import cast

from app.core.cursor import CursorPosition
from app.projects.models import ProjectStatus

_SORT_COLUMNS = {
    "created_at": "created_at",
    "name": "name_key",
    "updated_at": "updated_at",
}


class ProjectRepository:
    def get(self, connection: sqlite3.Connection, project_id: str) -> sqlite3.Row | None:
        return cast(
            sqlite3.Row | None,
            connection.execute(
                """
                SELECT id, name, description, name_key, status, created_at, updated_at
                FROM projects WHERE id = ?
                """,
                (project_id,),
            ).fetchone(),
        )

    def active_name_exists(
        self,
        connection: sqlite3.Connection,
        name_key: str,
        *,
        excluding_id: str | None = None,
    ) -> bool:
        if excluding_id is None:
            row = connection.execute(
                "SELECT 1 FROM projects WHERE status = 'active' AND name_key = ? LIMIT 1",
                (name_key,),
            ).fetchone()
        else:
            row = connection.execute(
                """
                SELECT 1 FROM projects
                WHERE status = 'active' AND name_key = ? AND id != ? LIMIT 1
                """,
                (name_key, excluding_id),
            ).fetchone()
        return row is not None

    def insert(
        self,
        connection: sqlite3.Connection,
        *,
        project_id: str,
        name: str,
        description: str | None,
        name_key: str,
        timestamp: str,
    ) -> None:
        connection.execute(
            """
            INSERT INTO projects (
                id, name, description, name_key, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'active', ?, ?)
            """,
            (project_id, name, description, name_key, timestamp, timestamp),
        )

    def update(
        self,
        connection: sqlite3.Connection,
        *,
        project_id: str,
        name: str,
        description: str | None,
        name_key: str,
        status: ProjectStatus,
        updated_at: str,
    ) -> None:
        connection.execute(
            """
            UPDATE projects
            SET name = ?, description = ?, name_key = ?, status = ?, updated_at = ?
            WHERE id = ?
            """,
            (name, description, name_key, status, updated_at, project_id),
        )

    def list_page(
        self,
        connection: sqlite3.Connection,
        *,
        status: ProjectStatus,
        sort_field: str,
        direction: str,
        limit: int,
        position: CursorPosition | None,
    ) -> Sequence[sqlite3.Row]:
        column = _SORT_COLUMNS.get(sort_field)
        if column is None or direction not in ("asc", "desc"):
            raise ValueError("Project sort order is invalid.")
        comparison = "<" if direction == "desc" else ">"
        sql = (
            "SELECT id, name, description, name_key, status, created_at, updated_at "
            "FROM projects WHERE status = ?"
        )
        parameters: list[str | int] = [status]
        if position is not None:
            sql += f" AND ({column} {comparison} ? OR ({column} = ? AND id > ?))"
            parameters.extend((position.sort_value, position.sort_value, position.last_id))
        sql += f" ORDER BY {column} {direction}, id ASC LIMIT ?"
        parameters.append(limit)
        return connection.execute(sql, parameters).fetchall()
