from __future__ import annotations

import errno
import importlib
import json
import logging
import ntpath
import os
import sqlite3
import stat
import tempfile
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, BinaryIO, Literal, Protocol, cast

from pydantic import BaseModel, ConfigDict, Field

from app.config import Settings
from app.core.actors import Actor, AuditAction
from app.core.canonical_json import canonical_bytes, loads
from app.core.clock import Clock, SystemClock, utc_timestamp
from app.core.errors import DomainError
from app.core.file_lock import FileLockTimeout, advisory_file_lock
from app.core.hashing import HashResult, PayloadTooLargeError, sha256_stream
from app.core.ids import new_ulid
from app.core.paths import (
    ImportFileNotFoundError,
    ImportFileTooLargeError,
    ImportPathNotAllowedError,
    UnsafePathError,
    safe_join,
    sanitise_filename,
)
from app.core.sqlite_errors import raise_sqlite_error
from app.idempotency.store import IdempotencyStore, validate_idempotency_key
from app.ingestion.import_path import resolve_import_source
from app.ingestion.models import (
    ImportPathIn,
    SourceFormat,
    SourceOrigin,
    SourceOut,
    SourcePage,
    SourcePageQuery,
)
from app.ingestion.repository import (
    SourceCursorPosition,
    SourceRepository,
    decode_source_cursor,
    encode_source_cursor,
    source_out,
)
from app.ingestion.sniff_magic import UnsupportedSourceFormatError, detect_source_format
from app.ingestion.upload import copy_stream_to_staging, is_read_only, set_read_only
from app.jobs.diagnostics import capture_failure
from app.projects.models import (
    ProjectCounts,
    WorkflowIntegrityStatus,
    WorkflowNextAction,
    WorkflowReasonCode,
    WorkflowReasonCount,
    WorkflowSourceDetail,
    WorkflowStage,
    WorkflowStageState,
)
from app.projects.repository import ProjectRepository
from app.projects.workflow import WORKFLOW_SOURCE_DETAILS_LIMIT, workflow_job_detail
from app.storage.commit import StagedCommit, StagedCommitFinalizationError
from app.storage.sqlite import Database
from app.storage.workspace import Workspace

_LOGGER = logging.getLogger("xagenticdb")
_COMPLETE_FILE = "complete.json"
_MAX_MANIFEST_BYTES = 64 * 1024
_WINDOWS_FILE_ATTRIBUTE_DIRECTORY = 0x10
_WINDOWS_FILE_ATTRIBUTE_NORMAL = 0x80
_WINDOWS_FILE_ATTRIBUTE_READONLY = 0x1
_WINDOWS_FILE_ATTRIBUTE_REPARSE_POINT = 0x400


class IdempotencyContext(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str = Field(min_length=1, max_length=128)
    method: Literal["POST"]
    path: str = Field(min_length=1, max_length=512)
    request_body: dict[str, Any]


class _CompletedSource(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal[1]
    source_id: str = Field(pattern=r"^[0-9A-HJKMNP-TV-Z]{26}$")
    project_id: str = Field(pattern=r"^[0-9A-HJKMNP-TV-Z]{26}$")
    original_name: str = Field(min_length=1, max_length=200)
    size_bytes: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    detected_format: SourceFormat
    imported_via: SourceOrigin
    stored_rel_path: str = Field(min_length=1, max_length=1024)
    duplicate_of: str | None = Field(default=None, pattern=r"^[0-9A-HJKMNP-TV-Z]{26}$")
    idempotency: IdempotencyContext | None = None


@dataclass(frozen=True, slots=True)
class ImportPathResult:
    source: SourceOut | None
    response_body: str | None = None
    replay: bool = False


class _AuditAppender(Protocol):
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
    ) -> Any: ...


@dataclass(slots=True)
class _LockEntry:
    lock: threading.Lock
    users: int


class _KeyedLockPool:
    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._entries: dict[tuple[str, ...], _LockEntry] = {}

    @contextmanager
    def hold(self, key: tuple[str, ...]) -> Iterator[None]:
        with self._guard:
            entry = self._entries.get(key)
            if entry is None:
                entry = _LockEntry(threading.Lock(), 0)
                self._entries[key] = entry
            entry.users += 1
        entry.lock.acquire()
        try:
            yield
        finally:
            entry.lock.release()
            with self._guard:
                entry.users -= 1
                if entry.users == 0:
                    self._entries.pop(key, None)


_LOCKS = _KeyedLockPool()


def _response_json(source: SourceOut) -> str:
    return json.dumps(
        source.model_dump(mode="json"),
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )


def _is_disk_full(error: OSError) -> bool:
    return error.errno in {errno.ENOSPC, getattr(errno, "EDQUOT", -1)} or getattr(
        error, "winerror", None
    ) in {39, 112}


def _failure_code(error: Exception) -> str:
    if isinstance(error, DomainError):
        candidate = error.code
    elif isinstance(error, PayloadTooLargeError | ImportFileTooLargeError):
        candidate = "PAYLOAD_TOO_LARGE"
    elif isinstance(error, UnsupportedSourceFormatError):
        candidate = "UNSUPPORTED_FORMAT"
    elif isinstance(error, (ImportPathNotAllowedError, UnsafePathError)):
        candidate = "PATH_NOT_ALLOWED"
    elif isinstance(error, FileNotFoundError):
        candidate = "FILE_NOT_FOUND"
    elif isinstance(error, OSError) and _is_disk_full(error):
        candidate = "DISK_SPACE_INSUFFICIENT"
    else:
        candidate = "IO_ERROR"
    return candidate if candidate.replace("_", "").isalnum() else "IO_ERROR"


def _is_reparse_point(metadata: os.stat_result) -> bool:
    return stat.S_ISLNK(metadata.st_mode) or bool(
        getattr(metadata, "st_file_attributes", 0) & _WINDOWS_FILE_ATTRIBUTE_REPARSE_POINT
    )


def _remove_staging_entry(
    path: Path,
    staging_root: Path,
    *,
    root_entry: bool = False,
    file_only: bool = False,
) -> None:
    if os.name != "nt":
        raise OSError("Handle-based staging cleanup is only available on Windows.")

    ctypes = cast(Any, importlib.import_module("ctypes"))
    from ctypes import Structure, wintypes

    class FileBasicInfo(Structure):
        _fields_ = [
            ("CreationTime", ctypes.c_longlong),
            ("LastAccessTime", ctypes.c_longlong),
            ("LastWriteTime", ctypes.c_longlong),
            ("ChangeTime", ctypes.c_longlong),
            ("FileAttributes", wintypes.DWORD),
        ]

    class FileDispositionInfo(Structure):
        _fields_ = [("DeleteFile", wintypes.BOOLEAN)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel32.CreateFileW
    create_file.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create_file.restype = wintypes.HANDLE
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL
    get_final_path = kernel32.GetFinalPathNameByHandleW
    get_final_path.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
    get_final_path.restype = wintypes.DWORD
    get_file_info = kernel32.GetFileInformationByHandleEx
    get_file_info.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    get_file_info.restype = wintypes.BOOL
    set_file_info = kernel32.SetFileInformationByHandle
    set_file_info.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    set_file_info.restype = wintypes.BOOL

    def normalize(value: str) -> str:
        if value.startswith("\\\\?\\UNC\\"):
            value = "\\\\" + value[8:]
        elif value.startswith("\\\\?\\"):
            value = value[4:]
        return ntpath.normcase(ntpath.normpath(value)).rstrip("\\/")

    def handle_path(handle: Any) -> str:
        capacity = 512
        while capacity <= 32768:
            buffer = ctypes.create_unicode_buffer(capacity)
            length = get_final_path(handle, buffer, capacity, 0)
            if length == 0:
                raise OSError(ctypes.get_last_error(), "Could not verify the staging handle.")
            if length < capacity:
                return normalize(buffer.value)
            capacity = length + 1
        raise OSError("The staging handle path is too long to verify.")

    def raise_last_error(message: str) -> None:
        code = ctypes.get_last_error()
        raise OSError(code, message)

    def remove_entry(
        entry_path: Path,
        allowed_root: str,
        *,
        is_root: bool = False,
        only_file: bool = False,
    ) -> None:
        access = 0x00010000 | 0x00000080 | 0x00000100  # DELETE, READ_ATTRIBUTES, WRITE_ATTRIBUTES
        share = 0x1 | 0x2 | 0x4  # read, write, and delete sharing
        open_existing = 3
        flags = 0x00200000 | 0x02000000  # OPEN_REPARSE_POINT, BACKUP_SEMANTICS
        handle = create_file(str(entry_path), access, share, None, open_existing, flags, None)
        if handle == ctypes.c_void_p(-1).value:
            code = ctypes.get_last_error()
            if code in (2, 3):
                return
            raise OSError(code, "Could not safely open a source staging entry.")

        try:
            actual_path = handle_path(handle)
            if is_root:
                if actual_path != allowed_root:
                    raise OSError("The source staging directory changed during cleanup.")
            else:
                try:
                    common = ntpath.commonpath((allowed_root, actual_path))
                except ValueError:
                    common = ""
                if common != allowed_root or actual_path == allowed_root:
                    raise OSError("Refusing to clean an entry outside source staging.")

            basic = FileBasicInfo()
            if not get_file_info(handle, 0, ctypes.byref(basic), ctypes.sizeof(basic)):
                raise_last_error("Could not inspect a source staging entry.")
            attributes = int(basic.FileAttributes)
            is_reparse = bool(attributes & _WINDOWS_FILE_ATTRIBUTE_REPARSE_POINT)
            is_directory = bool(attributes & _WINDOWS_FILE_ATTRIBUTE_DIRECTORY)

            if only_file and (is_directory or is_reparse):
                raise OSError("Refusing to remove a non-file source artifact.")

            if is_directory and not is_reparse:
                with os.scandir(actual_path) as entries:
                    names = [entry.name for entry in entries]
                for name in names:
                    remove_entry(Path(actual_path) / name, allowed_root)

            basic.FileAttributes &= ~_WINDOWS_FILE_ATTRIBUTE_READONLY
            if basic.FileAttributes == 0:
                basic.FileAttributes = _WINDOWS_FILE_ATTRIBUTE_NORMAL
            if not set_file_info(handle, 0, ctypes.byref(basic), ctypes.sizeof(basic)):
                raise_last_error("Could not clear the read-only staging attribute.")

            disposition = FileDispositionInfo(True)
            if not set_file_info(handle, 4, ctypes.byref(disposition), ctypes.sizeof(disposition)):
                raise_last_error("Could not remove a source staging entry.")
        finally:
            close_handle(handle)

    expected_root = normalize(os.path.abspath(staging_root))
    remove_entry(path, expected_root, is_root=root_entry, only_file=file_only)


def _open_posix_directory(path: Path) -> int:
    nofollow_flag = getattr(os, "O_NOFOLLOW", None)
    directory_flag = getattr(os, "O_DIRECTORY", None)
    if (
        not isinstance(nofollow_flag, int)
        or not isinstance(directory_flag, int)
        or os.open not in os.supports_dir_fd
    ):
        raise OSError("Safe source staging cleanup is unavailable on this system.")
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | nofollow_flag | directory_flag
    if not path.is_absolute() or not path.anchor:
        raise OSError("The source staging parent is not an absolute directory.")
    descriptor = os.open(path.anchor, flags)
    try:
        for component in path.parts[1:]:
            child_descriptor = os.open(component, flags, dir_fd=descriptor)
            metadata = os.fstat(child_descriptor)
            if not stat.S_ISDIR(metadata.st_mode):
                os.close(child_descriptor)
                raise OSError("The source staging parent is not a directory.")
            os.close(descriptor)
            descriptor = child_descriptor
        result = descriptor
        descriptor = -1
        return result
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def _remove_staging_entry_at(
    parent_descriptor: int,
    name: str,
    *,
    file_only: bool = False,
) -> None:
    metadata = os.stat(name, dir_fd=parent_descriptor, follow_symlinks=False)
    if file_only:
        if not stat.S_ISREG(metadata.st_mode):
            raise OSError("Refusing to remove a non-file source artifact.")
        nofollow_flag = getattr(os, "O_NOFOLLOW", None)
        if not isinstance(nofollow_flag, int) or os.open not in os.supports_dir_fd:
            raise OSError("Safe source artifact cleanup is unavailable on this system.")
        descriptor = os.open(
            name,
            os.O_RDONLY
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NONBLOCK", 0)
            | nofollow_flag,
            dir_fd=parent_descriptor,
        )
        try:
            opened = os.fstat(descriptor)
            if not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (
                metadata.st_dev,
                metadata.st_ino,
            ):
                raise OSError("The source artifact changed during cleanup.")
            os.unlink(name, dir_fd=parent_descriptor)
        finally:
            os.close(descriptor)
        return
    if stat.S_ISLNK(metadata.st_mode):
        os.unlink(name, dir_fd=parent_descriptor)
        return
    if not stat.S_ISDIR(metadata.st_mode):
        os.unlink(name, dir_fd=parent_descriptor)
        return

    nofollow_flag = getattr(os, "O_NOFOLLOW", None)
    directory_flag = getattr(os, "O_DIRECTORY", None)
    if not isinstance(nofollow_flag, int) or not isinstance(directory_flag, int):
        raise OSError("Safe source staging cleanup is unavailable on this system.")
    descriptor = os.open(
        name,
        os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | nofollow_flag | directory_flag,
        dir_fd=parent_descriptor,
    )
    try:
        opened = os.fstat(descriptor)
        if (opened.st_dev, opened.st_ino) != (metadata.st_dev, metadata.st_ino):
            raise OSError("The source staging entry changed during cleanup.")
        with os.scandir(descriptor) as entries:
            child_names = [entry.name for entry in entries]
        for child_name in child_names:
            _remove_staging_entry_at(descriptor, child_name)
        fchmod = getattr(os, "fchmod", None)
        if not callable(fchmod):
            raise OSError("Safe source staging cleanup is unavailable on this system.")
        fchmod(descriptor, stat.S_IMODE(opened.st_mode) | stat.S_IWUSR | stat.S_IXUSR)
    finally:
        os.close(descriptor)
    os.rmdir(name, dir_fd=parent_descriptor)


def _remove_final_file(path: Path) -> None:
    if os.name == "nt":
        _remove_staging_entry(path, path.parent, file_only=True)
        return
    if os.name == "posix":
        parent_descriptor = _open_posix_directory(path.parent)
        try:
            _remove_staging_entry_at(parent_descriptor, path.name, file_only=True)
        finally:
            os.close(parent_descriptor)
        return
    raise OSError("Safe source artifact cleanup is unavailable on this system.")


def _staging_parent_is_safe(path: Path) -> bool:
    chain = list(reversed((path, *path.parents)))
    for directory in chain:
        try:
            metadata = os.lstat(directory)
        except FileNotFoundError:
            return False
        if _is_reparse_point(metadata) or not stat.S_ISDIR(metadata.st_mode):
            raise OSError("Refusing to clean staging through a symlink or reparse point.")
    return True


class SourceService:
    def __init__(
        self,
        database: Database,
        workspace: Workspace,
        audit: _AuditAppender,
        settings: Settings,
        *,
        clock: Clock | None = None,
        id_generator: Callable[[], str] = new_ulid,
        repository: SourceRepository | None = None,
        project_repository: ProjectRepository | None = None,
        idempotency_store: IdempotencyStore | None = None,
    ) -> None:
        self.database = database
        self.workspace = workspace
        self.audit = audit
        self.settings = settings
        self.clock = clock or SystemClock()
        self.id_generator = id_generator
        self.repository = repository or SourceRepository()
        self.project_repository = project_repository or ProjectRepository()
        self.idempotency_store = idempotency_store or IdempotencyStore(clock=self.clock)

    @contextmanager
    def _project_ingestion_lock(self, project_id: str) -> Iterator[None]:
        try:
            lock_path = self.workspace.project_ingestion_lock_path(project_id)
        except ValueError:
            raise DomainError(
                "PROJECT_NOT_FOUND",
                "The requested project was not found.",
                status_code=404,
            ) from None
        try:
            with _LOCKS.hold(("project-ingestion", project_id)):
                with advisory_file_lock(lock_path):
                    yield
        except FileLockTimeout:
            raise DomainError(
                "DATABASE_BUSY",
                "Source intake for this Project is busy. Retry the request.",
                status_code=503,
                retryable=True,
            ) from None

    def receive_upload(
        self,
        project_id: str,
        stream: BinaryIO,
        filename: str,
        declared_size: int | None = None,
        actor: Actor | None = None,
    ) -> SourceOut:
        del declared_size  # The byte limit is enforced on the stream, not Content-Length.
        active_actor = actor or Actor()
        with self._project_ingestion_lock(project_id):
            self._recover_receiving_for_project_locked(project_id)
            result = self._receive(
                project_id,
                stream,
                filename,
                "upload",
                max_bytes=self.settings.max_upload_bytes,
                actor=active_actor,
                idempotency=None,
            )
        if result.source is None:
            raise RuntimeError("A successful upload did not return its stored source.")
        return result.source

    def import_from_path(
        self,
        project_id: str,
        command: ImportPathIn,
        actor: Actor | None = None,
        *,
        idempotency: IdempotencyContext | None = None,
    ) -> ImportPathResult:
        active_actor = actor or Actor()
        if idempotency is not None:
            checked_key = validate_idempotency_key(idempotency.key)
            idempotency = idempotency.model_copy(update={"key": checked_key})
        with self._project_ingestion_lock(project_id):
            if idempotency is not None:
                replay = self._lookup_idempotency(idempotency)
                if replay is not None:
                    return replay
            self._recover_receiving_for_project_locked(project_id)
            if idempotency is not None:
                replay = self._lookup_idempotency(idempotency)
                if replay is not None:
                    return replay
            return self._import_path(
                project_id,
                command,
                active_actor,
                idempotency=idempotency,
            )

    def _lookup_idempotency(self, context: IdempotencyContext) -> ImportPathResult | None:
        try:
            with self.database.unit_of_work(write=False) as connection:
                record = self.idempotency_store.lookup(
                    connection,
                    key=context.key,
                    method=context.method,
                    path=context.path,
                    request_body=context.request_body,
                )
                if record is None:
                    return None
                return ImportPathResult(
                    source=None, response_body=record.response_body, replay=True
                )
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def _import_path(
        self,
        project_id: str,
        command: ImportPathIn,
        actor: Actor,
        *,
        idempotency: IdempotencyContext | None,
    ) -> ImportPathResult:
        self._require_project_active(project_id)
        original_name = sanitise_filename(
            command.relative_path.replace("\\", "/").rsplit("/", 1)[-1]
        )
        try:
            with resolve_import_source(
                command,
                self.settings.import_roots,
                max_bytes=self.settings.sync_import_max_bytes,
            ) as opened:
                result = self._receive(
                    project_id,
                    opened.stream,
                    original_name,
                    "local_path",
                    max_bytes=self.settings.sync_import_max_bytes,
                    actor=actor,
                    idempotency=idempotency,
                )
        except ImportFileTooLargeError:
            raise DomainError(
                "PAYLOAD_TOO_LARGE",
                "The file exceeds the synchronous import limit. Use upload or raise "
                "XADB_SYNC_IMPORT_MAX_BYTES.",
                status_code=413,
            ) from None
        except ImportFileNotFoundError:
            raise DomainError(
                "FILE_NOT_FOUND",
                "The requested import file was not found under the configured root.",
                status_code=404,
            ) from None
        except (ImportPathNotAllowedError, UnsafePathError):
            raise DomainError(
                "PATH_NOT_ALLOWED",
                "The requested import path is not allowed.",
                status_code=403,
            ) from None
        except FileNotFoundError:
            raise DomainError(
                "FILE_NOT_FOUND",
                "The requested import file was not found under the configured root.",
                status_code=404,
            ) from None
        except PermissionError:
            raise DomainError(
                "PATH_NOT_ALLOWED",
                "The requested import file is not readable.",
                status_code=403,
            ) from None
        if result.source is None or (idempotency is not None and result.response_body is None):
            raise RuntimeError("A successful path import did not return its stored source.")
        return ImportPathResult(
            source=result.source,
            response_body=result.response_body,
            replay=False,
        )

    def _receive(
        self,
        project_id: str,
        stream: BinaryIO,
        filename: str,
        imported_via: SourceOrigin,
        *,
        max_bytes: int,
        actor: Actor,
        idempotency: IdempotencyContext | None,
    ) -> ImportPathResult:
        original_name = sanitise_filename(filename)
        source_id = self.id_generator()
        try:
            stage_dir = self.workspace.staging_dir(project_id, source_id)
        except ValueError:
            raise DomainError(
                "PROJECT_NOT_FOUND",
                "The requested project was not found.",
                status_code=404,
            ) from None
        stage_path = stage_dir / "payload"
        file_ready = False
        final_artifact_created = False
        final_artifact_cleanup_pending = False
        intent_created = False
        manifest: _CompletedSource | None = None
        try:
            self._begin_receive(
                project_id,
                source_id,
                original_name,
                imported_via,
                actor,
            )
            intent_created = True
            stage_dir.mkdir(parents=True, exist_ok=False)
            hash_result = copy_stream_to_staging(stream, stage_path, max_bytes=max_bytes)
            detected_format = detect_source_format(original_name, stage_path)
            set_read_only(stage_path)
            manifest = self._initial_manifest(
                source_id=source_id,
                project_id=project_id,
                original_name=original_name,
                imported_via=imported_via,
                detected_format=detected_format,
                hash_result=hash_result,
                idempotency=idempotency,
            )
            self._complete_manifest(stage_dir, manifest, stage_path)
            with _LOCKS.hold(("content", project_id, hash_result.sha256)):
                try:
                    if manifest is None:
                        raise RuntimeError("The source completion manifest was not created.")
                    manifest, final_artifact_created = self._finalize_filesystem(
                        stage_dir, manifest, stage_path
                    )
                    file_ready = True
                    source, response_body, stored_rel_path = self._store_completed(manifest, actor)
                    if stored_rel_path != manifest.stored_rel_path:
                        final_artifact_cleanup_pending = not (
                            self._cleanup_unreferenced_final_artifact(manifest)
                        )
                except Exception as finalization_error:
                    if isinstance(finalization_error, StagedCommitFinalizationError) or (
                        final_artifact_created
                        and isinstance(finalization_error, DomainError)
                        and finalization_error.code == "PROJECT_ARCHIVED"
                    ):
                        if manifest is not None:
                            final_artifact_cleanup_pending = not (
                                self._cleanup_unreferenced_final_artifact(manifest)
                            )
                    raise
            if not final_artifact_cleanup_pending:
                self._cleanup_staging(project_id, source_id)
            return ImportPathResult(
                source=source,
                response_body=response_body,
                replay=False,
            )
        except Exception as error:
            if intent_created and (
                not file_ready
                or (isinstance(error, DomainError) and error.code == "PROJECT_ARCHIVED")
            ):
                self._mark_failed(project_id, source_id, _failure_code(error), actor)
                if not final_artifact_cleanup_pending:
                    self._cleanup_staging(project_id, source_id)
            if isinstance(error, DomainError):
                raise
            if isinstance(error, (PayloadTooLargeError, ImportFileTooLargeError)):
                raise DomainError(
                    "PAYLOAD_TOO_LARGE",
                    "The file exceeds the configured source size limit.",
                    status_code=413,
                ) from None
            if isinstance(error, UnsupportedSourceFormatError):
                raise DomainError(
                    "UNSUPPORTED_FORMAT",
                    "The file format is not supported for source intake.",
                    status_code=422,
                ) from None
            if isinstance(error, FileNotFoundError):
                raise DomainError(
                    "FILE_NOT_FOUND",
                    "The requested import file was not found under the configured root.",
                    status_code=404,
                ) from None
            if isinstance(error, PermissionError) and imported_via == "local_path":
                raise DomainError(
                    "PATH_NOT_ALLOWED",
                    "The requested import file is not readable.",
                    status_code=403,
                ) from None
            if isinstance(error, OSError) and _is_disk_full(error):
                raise DomainError(
                    "DISK_SPACE_INSUFFICIENT",
                    "The workspace does not have enough free disk space to store this source.",
                    status_code=507,
                ) from None
            if isinstance(error, sqlite3.Error):
                raise_sqlite_error(error)
            failure = capture_failure(error, conversion=False)
            _LOGGER.error(
                "Source intake failed (source_id=%s); error_category=%s "
                "exception_type=%s safe_stack_frames=%s",
                source_id,
                failure.error_category,
                failure.exception_type,
                failure.stack_frames,
            )
            raise DomainError(
                "INTERNAL_ERROR",
                "The backend could not complete source intake.",
                status_code=500,
            ) from None

    def has_active_work(self, connection: sqlite3.Connection, project_id: str) -> bool:
        return self.repository.has_active_work(connection, project_id)

    def _begin_receive(
        self,
        project_id: str,
        source_id: str,
        original_name: str,
        imported_via: SourceOrigin,
        actor: Actor,
    ) -> None:
        try:
            with self.database.unit_of_work() as connection:
                self._require_project_active_in_transaction(connection, project_id)
                created_at = utc_timestamp(self.clock.now())
                self.repository.insert_receiving(
                    connection,
                    source_id=source_id,
                    project_id=project_id,
                    original_name=original_name,
                    imported_via=imported_via,
                    created_at=created_at,
                )
                self.audit.append(
                    connection,
                    actor,
                    "source.receive_started",
                    "source_file",
                    source_id,
                    project_id=project_id,
                    details={"source_id": source_id},
                )
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def begin_resumable_intake_in_transaction(
        self,
        connection: sqlite3.Connection,
        *,
        project_id: str,
        source_id: str,
        original_name: str,
        actor: Actor | None = None,
    ) -> None:
        if not connection.in_transaction:
            raise RuntimeError("Resumable Source intake requires the caller's transaction.")
        self._require_project_active_in_transaction(connection, project_id)
        timestamp = utc_timestamp(self.clock.now())
        self.repository.insert_receiving(
            connection,
            source_id=source_id,
            project_id=project_id,
            original_name=sanitise_filename(original_name),
            imported_via="upload",
            created_at=timestamp,
        )
        self.audit.append(
            connection,
            actor or Actor(),
            "source.receive_started",
            "source_file",
            source_id,
            project_id=project_id,
            details={"source_id": source_id},
        )

    def mark_resumable_intake_failed_in_transaction(
        self,
        connection: sqlite3.Connection,
        *,
        project_id: str,
        source_id: str,
        failure_code: str,
    ) -> None:
        if not connection.in_transaction:
            raise RuntimeError("Resumable Source failure requires the caller's transaction.")
        if self.repository.mark_failed(connection, source_id, project_id):
            self.audit.append(
                connection,
                Actor(kind="system"),
                "source.failed",
                "source_file",
                source_id,
                project_id=project_id,
                details={"source_id": source_id, "code": failure_code},
            )

    def finalize_resumable_staged_file(
        self,
        *,
        project_id: str,
        source_id: str,
        original_name: str,
        staged_path: Path,
        hash_result: HashResult,
        detected_format: SourceFormat,
        on_stored: Callable[[sqlite3.Connection], None] | None = None,
    ) -> SourceOut:
        stage_dir = self.workspace.staging_dir(project_id, source_id)
        if staged_path.parent.resolve() != stage_dir.resolve():
            raise ValueError("Resumable Source staging path is invalid.")
        manifest = self._initial_manifest(
            source_id=source_id,
            project_id=project_id,
            original_name=original_name,
            imported_via="upload",
            detected_format=detected_format,
            hash_result=hash_result,
            idempotency=None,
        )
        self._complete_manifest(stage_dir, manifest, staged_path)
        pending_cleanup = False
        try:
            with self._project_ingestion_lock(project_id):
                with _LOCKS.hold(("content", project_id, hash_result.sha256)):
                    manifest, created = self._finalize_filesystem(stage_dir, manifest, staged_path)
                    try:
                        source, _body, stored_rel_path = self._store_completed(
                            manifest, Actor(kind="system"), on_stored=on_stored
                        )
                        if stored_rel_path != manifest.stored_rel_path:
                            pending_cleanup = not self._cleanup_unreferenced_final_artifact(
                                manifest
                            )
                    except Exception:
                        if created:
                            pending_cleanup = not self._cleanup_unreferenced_final_artifact(
                                manifest
                            )
                        raise
            if not pending_cleanup:
                self._cleanup_staging(project_id, source_id)
            return source
        except Exception as error:
            try:
                with self.database.unit_of_work() as connection:
                    self.mark_resumable_intake_failed_in_transaction(
                        connection,
                        project_id=project_id,
                        source_id=source_id,
                        failure_code=_failure_code(error),
                    )
            except sqlite3.Error:
                _LOGGER.error(
                    "Could not record failed resumable Source intake; source_id=%s", source_id
                )
            if not pending_cleanup:
                self._cleanup_staging(project_id, source_id)
            raise

    def _initial_manifest(
        self,
        *,
        source_id: str,
        project_id: str,
        original_name: str,
        imported_via: SourceOrigin,
        detected_format: SourceFormat,
        hash_result: HashResult,
        idempotency: IdempotencyContext | None,
    ) -> _CompletedSource:
        final_path = safe_join(
            self.workspace.originals_dir(project_id),
            hash_result.sha256[:2],
            hash_result.sha256,
            original_name,
        )
        return _CompletedSource(
            version=1,
            source_id=source_id,
            project_id=project_id,
            original_name=original_name,
            size_bytes=hash_result.size_bytes,
            sha256=hash_result.sha256,
            detected_format=detected_format,
            imported_via=imported_via,
            stored_rel_path=self.workspace.relative_path(final_path),
            duplicate_of=None,
            idempotency=idempotency,
        )

    def _complete_manifest(
        self,
        stage_dir: Path,
        manifest: _CompletedSource,
        staged_path: Path,
    ) -> None:
        if not staged_path.is_file():
            raise FileNotFoundError("The completed source file is unavailable.")
        result = self._hash_file(staged_path, manifest.size_bytes)
        if result.sha256 != manifest.sha256 or result.size_bytes != manifest.size_bytes:
            raise OSError("The staged source does not match its completion metadata.")
        self._write_manifest(stage_dir, manifest)

    def _write_manifest(self, stage_dir: Path, manifest: _CompletedSource) -> None:
        manifest_path = stage_dir / _COMPLETE_FILE
        payload = canonical_bytes(manifest.model_dump(mode="json"))
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".complete-", suffix=".tmp", dir=stage_dir
        )
        temporary_path = Path(temporary_name)
        with os.fdopen(descriptor, "wb") as destination:
            destination.write(payload)
            destination.flush()
            os.fsync(destination.fileno())
        os.replace(temporary_path, manifest_path)

    def _read_manifest(self, stage_dir: Path) -> _CompletedSource:
        manifest_path = stage_dir / _COMPLETE_FILE
        if not manifest_path.is_file() or manifest_path.stat().st_size > _MAX_MANIFEST_BYTES:
            raise ValueError("The source completion manifest is missing or invalid.")
        value = loads(manifest_path.read_text(encoding="utf-8"))
        manifest = _CompletedSource.model_validate(value)
        if manifest.version != 1:
            raise ValueError("The source completion manifest version is unsupported.")
        return manifest

    def _finalize_filesystem(
        self,
        stage_dir: Path,
        manifest: _CompletedSource,
        staged_path: Path,
    ) -> tuple[_CompletedSource, bool]:
        final_artifact_created = False
        final_path = self._resolve_final_path(manifest)
        with self.database.connection() as connection:
            duplicate = self.repository.stored_by_hash(
                connection, manifest.project_id, manifest.sha256
            )
        if duplicate is not None:
            final_path = self._resolve_stored_path(
                manifest.project_id, str(duplicate["stored_rel_path"])
            )
            if not self._matches_file(final_path, manifest):
                raise DomainError(
                    "INTERNAL_ERROR",
                    "A previously stored source file could not be verified locally.",
                    status_code=500,
                )
            manifest = manifest.model_copy(
                update={
                    "stored_rel_path": self.workspace.relative_path(final_path),
                    "duplicate_of": str(duplicate["id"]),
                }
            )

        if staged_path.is_file():
            result = self._hash_file(staged_path, manifest.size_bytes)
            if result.sha256 != manifest.sha256 or result.size_bytes != manifest.size_bytes:
                raise ValueError("The staged source does not match its completion metadata.")
        else:
            self._require_hash_match(final_path, manifest)
        self._write_manifest(stage_dir, manifest)
        if final_path.exists():
            self._require_hash_match(final_path, manifest)
            if not is_read_only(final_path):
                set_read_only(final_path)
        elif staged_path.is_file():
            try:
                final_path = StagedCommit(staged_path).finalize(final_path)
                final_artifact_created = True
            except FileExistsError:
                # Another process may have won the atomic hard-link race after
                # our existence check. Reuse only the exact immutable bytes.
                if not final_path.is_file():
                    raise
                self._require_hash_match(final_path, manifest)
                if not is_read_only(final_path):
                    set_read_only(final_path)
        else:
            raise FileNotFoundError("The completed source file is unavailable.")
        return manifest, final_artifact_created

    def _store_completed(
        self,
        manifest: _CompletedSource,
        actor: Actor,
        *,
        on_stored: Callable[[sqlite3.Connection], None] | None = None,
    ) -> tuple[SourceOut, str | None, str]:
        final_path = self._resolve_final_path(manifest)
        self._require_hash_match(final_path, manifest)
        try:
            with self.database.unit_of_work() as connection:
                existing = self.repository.get(connection, manifest.source_id)
                if existing is None or existing["project_id"] != manifest.project_id:
                    raise RuntimeError("The source intent is unavailable in its transaction.")
                if existing["status"] == "stored":
                    if (
                        existing["original_name"] != manifest.original_name
                        or existing["size_bytes"] != manifest.size_bytes
                        or existing["sha256"] != manifest.sha256
                        or existing["detected_format"] != manifest.detected_format
                    ):
                        raise RuntimeError(
                            "The stored source does not match its recovery manifest."
                        )
                    stored_rel_path = str(existing["stored_rel_path"])
                    stored_path = self._resolve_stored_path(manifest.project_id, stored_rel_path)
                    self._require_hash_match(stored_path, manifest)
                    source = source_out(existing)
                    cached_response_body = None
                    if manifest.idempotency is not None:
                        record = self.idempotency_store.lookup(
                            connection,
                            key=manifest.idempotency.key,
                            method=manifest.idempotency.method,
                            path=manifest.idempotency.path,
                            request_body=manifest.idempotency.request_body,
                        )
                        if record is not None:
                            cached_response_body = record.response_body
                    if on_stored is not None:
                        on_stored(connection)
                    return source, cached_response_body, stored_rel_path
                if existing["status"] != "receiving":
                    raise DomainError(
                        "SOURCE_NOT_RECEIVING",
                        "The source intake is no longer available for finalization.",
                        status_code=409,
                    )
                self._require_project_active_in_transaction(connection, manifest.project_id)
                duplicate = self.repository.stored_by_hash(
                    connection, manifest.project_id, manifest.sha256
                )
                stored_rel_path = manifest.stored_rel_path
                duplicate_of = manifest.duplicate_of
                if duplicate is not None and duplicate["id"] != manifest.source_id:
                    stored_rel_path = str(duplicate["stored_rel_path"])
                    duplicate_of = str(duplicate["id"])
                self.repository.mark_stored(
                    connection,
                    source_id=manifest.source_id,
                    stored_rel_path=stored_rel_path,
                    size_bytes=manifest.size_bytes,
                    sha256=manifest.sha256,
                    detected_format=manifest.detected_format,
                    duplicate_of=duplicate_of,
                )
                self.audit.append(
                    connection,
                    actor,
                    "source.stored",
                    "source_file",
                    manifest.source_id,
                    project_id=manifest.project_id,
                    details={
                        "source_id": manifest.source_id,
                        "sha256": manifest.sha256,
                        "size_bytes": manifest.size_bytes,
                        "detected_format": manifest.detected_format,
                        "duplicate_of": duplicate_of,
                    },
                )
                row = self.repository.get(connection, manifest.source_id)
                if row is None:
                    raise RuntimeError("Stored source could not be read in its transaction.")
                source = source_out(row)
                response_body: str | None = None
                if manifest.idempotency is not None:
                    response_body = _response_json(source)
                    self.idempotency_store.remember(
                        connection,
                        key=manifest.idempotency.key,
                        method=manifest.idempotency.method,
                        path=manifest.idempotency.path,
                        request_body=manifest.idempotency.request_body,
                        response_status=201,
                        response_body=response_body,
                    )
                if on_stored is not None:
                    on_stored(connection)
                return source, response_body, stored_rel_path
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def _require_project_active(self, project_id: str) -> None:
        try:
            with self.database.unit_of_work(write=False) as connection:
                self._require_project_active_in_transaction(connection, project_id)
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def _require_project_active_in_transaction(
        self, connection: sqlite3.Connection, project_id: str
    ) -> sqlite3.Row:
        project = self.project_repository.get(connection, project_id)
        if project is None:
            raise DomainError(
                "PROJECT_NOT_FOUND",
                "The requested project was not found.",
                status_code=404,
            )
        if project["status"] != "active":
            raise DomainError(
                "PROJECT_ARCHIVED",
                "Sources cannot be changed while the project is archived.",
                status_code=409,
            )
        return project

    def _mark_failed(
        self,
        project_id: str,
        source_id: str,
        code: str,
        actor: Actor,
    ) -> None:
        try:
            with self.database.unit_of_work() as connection:
                if self.repository.mark_failed(connection, source_id, project_id):
                    self.audit.append(
                        connection,
                        actor,
                        "source.failed",
                        "source_file",
                        source_id,
                        project_id=project_id,
                        details={"source_id": source_id, "code": code},
                    )
        except sqlite3.Error as error:
            failure = capture_failure(error, conversion=False)
            _LOGGER.error(
                "Could not mark source failed (source_id=%s, code=%s); "
                "error_category=%s exception_type=%s safe_stack_frames=%s",
                source_id,
                code,
                failure.error_category,
                failure.exception_type,
                failure.stack_frames,
            )

    def _cleanup_staging(self, project_id: str, source_id: str) -> bool:
        stage_dir: Path | None = None
        try:
            stage_dir = self.workspace.staging_dir(project_id, source_id)
            if os.name == "posix":
                try:
                    parent_descriptor = _open_posix_directory(stage_dir.parent)
                except FileNotFoundError:
                    if not os.path.lexists(stage_dir):
                        return True
                    raise
                try:
                    try:
                        _remove_staging_entry_at(parent_descriptor, stage_dir.name)
                    except FileNotFoundError:
                        return True
                    try:
                        os.stat(stage_dir.name, dir_fd=parent_descriptor, follow_symlinks=False)
                    except FileNotFoundError:
                        return True
                    raise OSError("Source staging artifacts remain after cleanup.")
                finally:
                    os.close(parent_descriptor)
            if not _staging_parent_is_safe(stage_dir.parent):
                return True
            if not os.path.lexists(stage_dir):
                return True
            _remove_staging_entry(stage_dir, stage_dir, root_entry=True)
            if os.path.lexists(stage_dir):
                raise OSError("Source staging artifacts remain after cleanup.")
            return True
        except Exception as error:
            failure = capture_failure(error, conversion=False)
            _LOGGER.error(
                "Could not clean source staging (source_id=%s); error_category=%s "
                "exception_type=%s safe_stack_frames=%s",
                source_id,
                failure.error_category,
                failure.exception_type,
                failure.stack_frames,
            )
            if stage_dir is not None and os.path.lexists(stage_dir):
                _LOGGER.error("Source staging artifacts remain (source_id=%s).", source_id)
            return False

    def _cleanup_unreferenced_final_artifact(self, manifest: _CompletedSource) -> bool:
        try:
            final_path = self._resolve_final_path(manifest)
            raw_path = self.workspace.root / Path(manifest.stored_rel_path)
            if raw_path.is_symlink():
                _LOGGER.error(
                    "Refusing to clean a symlinked source artifact (source_id=%s).",
                    manifest.source_id,
                )
                return False
            if not final_path.exists():
                return True
            if not self._matches_file(final_path, manifest):
                _LOGGER.error(
                    "Refusing to clean a source artifact that does not match its manifest "
                    "(source_id=%s).",
                    manifest.source_id,
                )
                return False
            stored_rel_path = self.workspace.relative_path(final_path)
            with self.database.unit_of_work() as connection:
                if self.repository.stored_path_is_referenced(connection, stored_rel_path):
                    return True
                if raw_path.is_symlink() or not self._matches_file(final_path, manifest):
                    _LOGGER.error(
                        "Source artifact changed while cleanup was pending (source_id=%s).",
                        manifest.source_id,
                    )
                    return False
                _remove_final_file(final_path)
            return True
        except Exception as error:
            failure = capture_failure(error, conversion=False)
            _LOGGER.error(
                "Could not clean an unreferenced source artifact (source_id=%s); "
                "error_category=%s exception_type=%s safe_stack_frames=%s",
                manifest.source_id,
                failure.error_category,
                failure.exception_type,
                failure.stack_frames,
            )
            return False

    def _resolve_final_path(self, manifest: _CompletedSource) -> Path:
        try:
            candidate = self.workspace.resolve_relative(manifest.stored_rel_path)
        except (ValueError, OSError, RuntimeError) as error:
            raise ValueError("The source final path is invalid.") from error
        originals_root = self.workspace.originals_dir(manifest.project_id).resolve()
        relative = PurePosixPath(manifest.stored_rel_path)
        windows = PureWindowsPath(manifest.stored_rel_path)
        if (
            relative.is_absolute()
            or windows.is_absolute()
            or bool(windows.drive)
            or ":" in manifest.stored_rel_path
            or ".." in relative.parts
            or ".." in windows.parts
            or not candidate.is_relative_to(originals_root)
        ):
            raise ValueError("The source final path is outside the project originals directory.")
        return candidate

    def _resolve_stored_path(self, project_id: str, stored_rel_path: str) -> Path:
        try:
            candidate = self.workspace.resolve_relative(stored_rel_path)
        except (ValueError, OSError, RuntimeError) as error:
            raise ValueError("The stored source path is invalid.") from error
        originals_root = self.workspace.originals_dir(project_id).resolve()
        relative = PurePosixPath(stored_rel_path)
        windows = PureWindowsPath(stored_rel_path)
        if (
            relative.is_absolute()
            or windows.is_absolute()
            or bool(windows.drive)
            or ":" in stored_rel_path
            or ".." in relative.parts
            or ".." in windows.parts
            or not candidate.is_relative_to(originals_root)
        ):
            raise ValueError("The stored source path is outside project storage.")
        return candidate

    def _require_hash_match(self, path: Path, manifest: _CompletedSource) -> None:
        if not path.is_file():
            raise FileNotFoundError("The finalized source file is unavailable.")
        result = self._hash_file(path, manifest.size_bytes)
        if result.size_bytes != manifest.size_bytes or result.sha256 != manifest.sha256:
            raise OSError("The finalized source does not match its completion metadata.")

    @staticmethod
    def _hash_file(path: Path, expected_size: int) -> HashResult:
        with path.open("rb") as source:
            return sha256_stream(source, max_bytes=expected_size)

    def recover_interrupted(self) -> None:
        try:
            with self.database.connection() as connection:
                project_ids = connection.execute(
                    "SELECT DISTINCT project_id FROM source_files "
                    "WHERE status IN ('receiving', 'stored', 'failed') ORDER BY project_id"
                ).fetchall()
        except sqlite3.Error as error:
            raise_sqlite_error(error)

        for project_row in project_ids:
            project_id = str(project_row["project_id"])
            try:
                with self._project_ingestion_lock(project_id):
                    self._recover_project_locked(project_id)
            except DomainError as error:
                if error.code != "DATABASE_BUSY":
                    raise
                _LOGGER.warning(
                    "Skipping source recovery while Project intake is active (project_id=%s).",
                    project_id,
                )

    def _recovery_rows(self, project_id: str, *, terminal: bool) -> Iterator[sqlite3.Row]:
        last_id = ""
        while True:
            try:
                with self.database.connection() as connection:
                    if terminal:
                        rows = connection.execute(
                            "SELECT project_id, id, status FROM source_files "
                            "WHERE project_id = ? AND status IN ('stored', 'failed') "
                            "AND id > ? ORDER BY id LIMIT 100",
                            (project_id, last_id),
                        ).fetchall()
                    else:
                        rows = connection.execute(
                            "SELECT s.* FROM source_files AS s WHERE s.project_id = ? "
                            "AND s.status = 'receiving' AND s.id > ? "
                            "AND NOT EXISTS (SELECT 1 FROM upload_sessions AS u "
                            "WHERE u.project_id = s.project_id AND u.source_id = s.id "
                            "AND u.state IN ('active', 'finalizing')) "
                            "ORDER BY s.id LIMIT 100",
                            (project_id, last_id),
                        ).fetchall()
            except sqlite3.Error as error:
                raise_sqlite_error(error)
            if not rows:
                return
            last_id = str(rows[-1]["id"])
            yield from rows

    def _recover_receiving_for_project_locked(self, project_id: str) -> None:
        for row in self._recovery_rows(project_id, terminal=False):
            self._recover_receiving_row(row)

    def _recover_project_locked(self, project_id: str) -> None:
        self._recover_receiving_for_project_locked(project_id)
        for row in self._recovery_rows(project_id, terminal=True):
            self._cleanup_terminal_source(row)

    def _recover_receiving_row(self, row: sqlite3.Row) -> None:
        project_id = str(row["project_id"])
        source_id = str(row["id"])
        stage_dir = self.workspace.staging_dir(project_id, source_id)
        final_artifact_cleanup_pending = False
        try:
            manifest = self._read_manifest(stage_dir)
            if (
                manifest.source_id != source_id
                or manifest.project_id != project_id
                or manifest.original_name != row["original_name"]
                or manifest.imported_via != row["imported_via"]
            ):
                raise ValueError("The source completion manifest does not match its intent.")
            with _LOCKS.hold(("content", project_id, manifest.sha256)):
                final_artifact_created = False
                staged_path = stage_dir / "payload"
                try:
                    manifest, final_artifact_created = self._finalize_filesystem(
                        stage_dir, manifest, staged_path
                    )
                    _, _, stored_rel_path = self._store_completed(manifest, Actor(kind="system"))
                    if stored_rel_path != manifest.stored_rel_path:
                        final_artifact_cleanup_pending = not (
                            self._cleanup_unreferenced_final_artifact(manifest)
                        )
                except Exception as finalization_error:
                    terminal_failure = isinstance(
                        finalization_error, (OSError, ValueError, TypeError, KeyError)
                    ) or (
                        isinstance(finalization_error, DomainError)
                        and finalization_error.code not in {"DATABASE_BUSY", "INTERNAL_ERROR"}
                    )
                    if isinstance(finalization_error, StagedCommitFinalizationError) or (
                        final_artifact_created and terminal_failure
                    ):
                        final_artifact_cleanup_pending = not (
                            self._cleanup_unreferenced_final_artifact(manifest)
                        )
                    raise
        except DomainError as error:
            if error.code in {"DATABASE_BUSY", "INTERNAL_ERROR"}:
                raise
            self._mark_failed(project_id, source_id, _failure_code(error), Actor(kind="system"))
            if not final_artifact_cleanup_pending:
                self._cleanup_staging(project_id, source_id)
        except sqlite3.Error as error:
            raise_sqlite_error(error)
        except (OSError, ValueError, TypeError, KeyError) as error:
            self._mark_failed(project_id, source_id, _failure_code(error), Actor(kind="system"))
            if not final_artifact_cleanup_pending:
                self._cleanup_staging(project_id, source_id)
        else:
            if not final_artifact_cleanup_pending:
                self._cleanup_staging(project_id, source_id)

    def _cleanup_terminal_source(self, row: sqlite3.Row) -> None:
        project_id = str(row["project_id"])
        source_id = str(row["id"])
        stage_dir = self.workspace.staging_dir(project_id, source_id)
        if (stage_dir / _COMPLETE_FILE).exists():
            try:
                manifest = self._read_manifest(stage_dir)
                if manifest.source_id != source_id or manifest.project_id != project_id:
                    raise ValueError("The source completion manifest does not match its intent.")
            except (OSError, ValueError, TypeError, KeyError) as error:
                failure = capture_failure(error, conversion=False)
                _LOGGER.error(
                    "Could not verify pending source artifact cleanup (source_id=%s); "
                    "error_category=%s exception_type=%s safe_stack_frames=%s",
                    source_id,
                    failure.error_category,
                    failure.exception_type,
                    failure.stack_frames,
                )
                return
            if not self._cleanup_unreferenced_final_artifact(manifest):
                return
        self._cleanup_staging(project_id, source_id)

    def _matches_file(self, path: Path, manifest: _CompletedSource) -> bool:
        if not path.is_file():
            return False
        try:
            self._require_hash_match(path, manifest)
            return True
        except (OSError, PayloadTooLargeError):
            return False

    def get_for_project(self, project_id: str, source_id: str) -> SourceOut:
        try:
            with self.database.unit_of_work(write=False) as connection:
                row = self.repository.get_for_project(connection, source_id, project_id)
                if row is None:
                    raise DomainError(
                        "SOURCE_NOT_FOUND",
                        "The requested source was not found in this Project.",
                        status_code=404,
                    )
                return source_out(row)
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def list(self, project_id: str, query: SourcePageQuery) -> SourcePage:
        field = query.sort.field
        direction = query.sort.direction
        position: SourceCursorPosition | None = None
        if query.cursor is not None:
            position = decode_source_cursor(
                query.cursor,
                project_id=project_id,
                field=field,
                direction=direction,
            )
        try:
            with self.database.unit_of_work(write=False) as connection:
                if self.project_repository.get(connection, project_id) is None:
                    raise DomainError(
                        "PROJECT_NOT_FOUND",
                        "The requested project was not found.",
                        status_code=404,
                    )
                rows = list(
                    self.repository.list_page(
                        connection,
                        project_id=project_id,
                        query=query,
                        position=position,
                    )
                )
                has_next = len(rows) > query.limit
                page_rows = rows[: query.limit]
                items = tuple(source_out(row) for row in page_rows)
                next_cursor = None
                if has_next and page_rows:
                    last = page_rows[-1]
                    raw_value = last[field]
                    sort_value: str | int
                    if field == "size_bytes":
                        sort_value = -1 if raw_value is None else int(raw_value)
                    else:
                        sort_value = str(raw_value)
                    next_cursor = encode_source_cursor(
                        sort_value=sort_value,
                        last_id=str(last["id"]),
                        project_id=project_id,
                        field=field,
                        direction=direction,
                    )
                return SourcePage(items=items, next_cursor=next_cursor, limit=query.limit)
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def counts_for_project(
        self, project_id: str, connection: sqlite3.Connection | None = None
    ) -> ProjectCounts:
        try:
            if connection is not None:
                sources = self.repository.count_stored(connection, project_id)
            else:
                with self.database.connection() as owned_connection:
                    sources = self.repository.count_stored(owned_connection, project_id)
            return ProjectCounts(sources=sources, datasets=0, valid_versions=0)
        except sqlite3.Error as error:
            raise_sqlite_error(error)

    def stage_status(self, project_id: str) -> Mapping[WorkflowStage, WorkflowStageState]:
        try:
            with self.database.connection() as connection:
                counts = self.repository.workflow_counts(connection, project_id)
                rows = self.repository.workflow_source_details(
                    connection, project_id, WORKFLOW_SOURCE_DETAILS_LIMIT + 1
                )
        except sqlite3.Error as error:
            raise_sqlite_error(error)
        if counts["failed"] > 0 or counts["cancelled"] > 0 or counts["integrity_mismatch"] > 0:
            status: Literal["not_started", "running", "needs_attention", "done"] = "needs_attention"
        elif counts["receiving"] > 0:
            status = "running"
        elif counts["stored"] > 0:
            status = "done"
        else:
            status = "not_started"

        details: list[WorkflowSourceDetail] = []
        for row in rows[:WORKFLOW_SOURCE_DETAILS_LIMIT]:
            upload_job = None
            if row["upload_job_id"] is not None:
                upload_job = workflow_job_detail(
                    {
                        "id": row["upload_job_id"],
                        "state": row["upload_job_state"],
                        "progress_json": row["upload_progress_json"],
                        "error_code": row["upload_error_code"],
                        "failure_payload_json": row["upload_failure_payload_json"],
                        "phase_payload_json": row["upload_phase_payload_json"],
                    }
                )
            intake_status = row["status"]
            integrity_status = {
                "ok": "verified",
                "unverified": "unverified",
                "mismatch": "mismatch",
            }.get(row["integrity_status"], "unverified")
            reasons: list[str] = []
            if intake_status == "receiving":
                reasons.append("intake_in_progress")
            elif intake_status == "failed":
                reasons.append(
                    "intake_cancelled"
                    if upload_job is not None and upload_job.state == "cancelled"
                    else "intake_failed"
                )
            if integrity_status == "mismatch":
                reasons.append("integrity_mismatch")
            details.append(
                WorkflowSourceDetail(
                    source_id=str(row["id"]),
                    filename=str(row["original_name"]),
                    intake_status=intake_status,
                    integrity_status=cast(WorkflowIntegrityStatus, integrity_status),
                    duplicate_content=row["duplicate_of"] is not None,
                    upload_job=upload_job,
                    reason_codes=tuple(cast(WorkflowReasonCode, reason) for reason in reasons),
                    next_action=WorkflowNextAction(
                        label=("Review intake" if reasons else "Open Sources"),
                        route=f"/p/{project_id}/sources#source-{row['id']}",
                    ),
                )
            )

        reason_counts = tuple(
            WorkflowReasonCount(code=cast(WorkflowReasonCode, code), count=counts[key])
            for code, key in (
                ("intake_in_progress", "receiving"),
                ("intake_failed", "failed"),
                ("intake_cancelled", "cancelled"),
                ("integrity_mismatch", "integrity_mismatch"),
            )
            if counts[key] > 0
        )
        return {
            "intake": WorkflowStageState(
                status=status,
                detail_counts=counts,
                reason_counts=reason_counts,
                source_details=tuple(details),
                source_details_truncated=len(rows) > WORKFLOW_SOURCE_DETAILS_LIMIT,
                next_action=WorkflowNextAction(
                    label="Open Sources", route=f"/p/{project_id}/sources"
                ),
            )
        }
