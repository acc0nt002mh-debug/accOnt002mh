from __future__ import annotations

import hashlib
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from app.core.clock import Clock, SystemClock, utc_timestamp
from app.storage.sqlite import Database

_MIGRATION_NAME = re.compile(r"^(?P<version>[0-9]{4})_(?P<name>[a-z0-9_]+)\.sql$")
_COMMENT_ONLY = re.compile(r"(?s)(?:\s|--[^\r\n]*|/\*.*?\*/)*$")


class MigrationError(RuntimeError):
    pass


class MigrationChecksumMismatch(MigrationError):
    pass


@dataclass(frozen=True, slots=True)
class MigrationRecord:
    version: int
    name: str
    checksum: str
    applied_at: str


class Migrator:
    def __init__(
        self,
        database: Database,
        migration_dir: Path | str | None = None,
        *,
        clock: Clock | None = None,
    ) -> None:
        self.database = database
        self.migration_dir = (
            Path(migration_dir)
            if migration_dir is not None
            else Path(__file__).with_name("migrations")
        )
        self.clock = clock or SystemClock()

    def apply_all(self) -> tuple[MigrationRecord, ...]:
        migrations = self._migration_files()
        self._verify_applied_checksums(migrations)
        newly_applied: list[MigrationRecord] = []
        for version, name, _path, raw_sql, checksum in migrations:
            with self.database.unit_of_work() as connection:
                if self._has_schema_version(connection):
                    row = connection.execute(
                        "SELECT version, name, checksum, applied_at "
                        "FROM schema_version WHERE version = ?",
                        (version,),
                    ).fetchone()
                    if row is not None:
                        self._verify_record(row, name, checksum)
                        continue

                self._execute_script(connection, raw_sql.decode("utf-8"))
                applied_at = utc_timestamp(self.clock.now())
                connection.execute(
                    "INSERT INTO schema_version(version, name, checksum, applied_at) "
                    "VALUES (?, ?, ?, ?)",
                    (version, name, checksum, applied_at),
                )
                newly_applied.append(
                    MigrationRecord(
                        version=version,
                        name=name,
                        checksum=checksum,
                        applied_at=applied_at,
                    )
                )
        return tuple(newly_applied)

    def _migration_files(self) -> list[tuple[int, str, Path, bytes, str]]:
        if not self.migration_dir.is_dir():
            return []
        found: list[tuple[int, str, Path, bytes, str]] = []
        seen_versions: set[int] = set()
        for path in sorted(self.migration_dir.glob("*.sql")):
            match = _MIGRATION_NAME.fullmatch(path.name)
            if match is None:
                raise MigrationError(f"Migration filename is invalid: {path.name}")
            version = int(match.group("version"))
            if version in seen_versions:
                raise MigrationError(f"Migration version {version} is duplicated.")
            seen_versions.add(version)
            raw_sql = path.read_bytes()
            checksum = hashlib.sha256(raw_sql).hexdigest()
            found.append((version, match.group("name"), path, raw_sql, checksum))
        found.sort(key=lambda item: item[0])
        return found

    def _verify_applied_checksums(
        self,
        migrations: list[tuple[int, str, Path, bytes, str]],
    ) -> None:
        known = {version: (name, checksum) for version, name, _, _, checksum in migrations}
        with self.database.connection() as connection:
            if not self._has_schema_version(connection):
                return
            rows = connection.execute(
                "SELECT version, name, checksum, applied_at FROM schema_version ORDER BY version"
            ).fetchall()
        for row in rows:
            version = int(row["version"])
            if version not in known:
                raise MigrationError(f"Applied migration {version:04d} has no migration file.")
            name, checksum = known[version]
            self._verify_record(row, name, checksum)

    @staticmethod
    def _verify_record(row: sqlite3.Row, name: str, checksum: str) -> None:
        if row["name"] != name or row["checksum"] != checksum:
            raise MigrationChecksumMismatch(
                "Applied migration "
                f"{int(row['version']):04d} no longer matches its recorded checksum."
            )

    @staticmethod
    def _has_schema_version(connection: sqlite3.Connection) -> bool:
        row = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_version'"
        ).fetchone()
        return row is not None

    @classmethod
    def _execute_script(cls, connection: sqlite3.Connection, script: str) -> None:
        statement = ""
        for character in script:
            statement += character
            if character == ";" and sqlite3.complete_statement(statement):
                sql = statement.strip()
                if sql:
                    connection.execute(sql)
                statement = ""
        if statement.strip() and not _COMMENT_ONLY.fullmatch(statement):
            raise MigrationError("Migration ended with an incomplete SQL statement.")
