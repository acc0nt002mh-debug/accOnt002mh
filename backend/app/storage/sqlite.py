from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

BUSY_TIMEOUT_MS = 5000


class _XAgenticDBConnection(sqlite3.Connection):
    deletion_operation_id: str | None = None


@contextmanager
def deletion_authorization(
    connection: sqlite3.Connection,
    operation_id: str,
) -> Iterator[None]:
    if not isinstance(connection, _XAgenticDBConnection) or not connection.in_transaction:
        raise RuntimeError("Deletion authorization requires an application write transaction.")
    if connection.deletion_operation_id is not None:
        raise RuntimeError("Nested deletion authorization is not allowed.")
    connection.deletion_operation_id = operation_id
    try:
        yield
    finally:
        connection.deletion_operation_id = None


class Database:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._uow_state = threading.local()

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self.path,
            timeout=BUSY_TIMEOUT_MS / 1000,
            isolation_level=None,
            factory=_XAgenticDBConnection,
        )
        connection.row_factory = sqlite3.Row
        connection.create_function(
            "xadb_deletion_operation_id",
            0,
            lambda: connection.deletion_operation_id,
        )
        try:
            journal_mode = connection.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA recursive_triggers=ON")
            connection.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
            connection.execute("PRAGMA synchronous=NORMAL")
            if str(journal_mode).lower() != "wal":
                raise RuntimeError("SQLite did not enable WAL journal mode.")
            return connection
        except BaseException:
            connection.close()
            raise

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        connection = self.connect()
        try:
            yield connection
        finally:
            if connection.in_transaction:
                connection.rollback()
            connection.close()

    def unit_of_work(self, *, write: bool = True) -> UnitOfWork:
        return UnitOfWork(self, write=write)


class UnitOfWork:
    def __init__(self, database: Database, *, write: bool = True) -> None:
        self._database = database
        self._write = write
        self._connection: sqlite3.Connection | None = None
        self._entered = False

    def __enter__(self) -> sqlite3.Connection:
        if self._entered:
            raise RuntimeError("A Unit of Work cannot be entered more than once.")
        if getattr(self._database._uow_state, "active", False):
            raise RuntimeError("Nested Unit of Work ownership is not allowed.")
        connection = self._database.connect()
        try:
            if connection.in_transaction:
                raise RuntimeError("Unit of Work received a connection with an active transaction.")
            connection.execute("BEGIN IMMEDIATE" if self._write else "BEGIN")
        except BaseException:
            connection.close()
            raise
        self._database._uow_state.active = True
        self._connection = connection
        self._entered = True
        return connection

    def __exit__(
        self,
        exc_type: object,
        exc: object,
        traceback: object,
    ) -> Literal[False]:
        connection = self._connection
        if connection is None:
            return False
        try:
            if exc_type is None:
                try:
                    connection.commit()
                except BaseException:
                    if connection.in_transaction:
                        connection.rollback()
                    raise
            elif connection.in_transaction:
                connection.rollback()
        finally:
            connection.close()
            self._connection = None
            self._database._uow_state.active = False
        return False
