from __future__ import annotations

import ctypes
import errno
import hashlib
import os
import re
import sqlite3
import stat
from pathlib import Path, PurePosixPath
from typing import Any

from app.core.canonical_json import sha256
from app.storage.workspace import Workspace

_ARTIFACT_KINDS = frozenset({"raw_text_parquet", "typed_parquet"})
_ARTIFACT_ID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
_FILE_ATTRIBUTE_REPARSE_POINT = 0x0400
_HASH_CHUNK_BYTES = 1024 * 1024


class DeletionUnsupportedError(OSError):
    """The platform cannot safely delete the validated artifact object."""


def _is_reparse_point(path: Path) -> bool:
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        raise
    if stat.S_ISLNK(metadata.st_mode):
        return True
    attributes = int(getattr(metadata, "st_file_attributes", 0))
    return bool(attributes & _FILE_ATTRIBUTE_REPARSE_POINT)


def referenced_paths(connection: sqlite3.Connection) -> set[str]:
    rows = connection.execute(
        """SELECT stored_rel_path FROM source_files WHERE stored_rel_path IS NOT NULL
           UNION SELECT stored_rel_path FROM artifacts
           UNION SELECT stored_rel_path FROM upload_chunks WHERE stored_rel_path IS NOT NULL"""
    ).fetchall()
    return {canonical_path_key(str(row[0])) for row in rows if row[0] is not None}


def artifact_path_is_referenced(
    connection: sqlite3.Connection,
    relative_path: str,
    *,
    excluding_artifact_id: str,
) -> bool:
    """Check whether any other Source, Artifact, or upload chunk owns this path."""
    rows = connection.execute(
        """SELECT stored_rel_path FROM source_files WHERE stored_rel_path IS NOT NULL
           UNION SELECT stored_rel_path FROM artifacts WHERE id != ?
           UNION SELECT stored_rel_path FROM upload_chunks WHERE stored_rel_path IS NOT NULL""",
        (excluding_artifact_id,),
    ).fetchall()
    expected_key = canonical_path_key(relative_path)
    return any(
        row[0] is not None and canonical_path_key(str(row[0])) == expected_key for row in rows
    )


def canonical_path_key(relative_path: str) -> str:
    return sha256(relative_path.replace("\\", "/").casefold())


def safe_artifact_path(workspace: Workspace, project_id: str, relative_path: str) -> Path:
    if type(relative_path) is not str or "\\" in relative_path:
        raise ValueError("Artifact path is not a canonical relative path.")
    parts = PurePosixPath(relative_path).parts
    if (
        len(parts) != 6
        or "/".join(parts) != relative_path
        or parts[0] != "projects"
        or parts[1] != project_id
        or parts[2] != "artifacts"
        or parts[3] not in _ARTIFACT_KINDS
        or not _ARTIFACT_ID.fullmatch(parts[4])
        or parts[5] != "data.parquet"
    ):
        raise ValueError("Artifact path is outside the canonical artifact layout.")

    candidate = workspace.root.joinpath(*parts)
    artifact_root = workspace.project_dir(project_id) / "artifacts"
    try:
        candidate.relative_to(artifact_root)
    except ValueError as error:
        raise ValueError("Artifact path is outside the Project artifact directory.") from error

    current = workspace.root
    for index, part in enumerate(parts):
        current = current / part
        try:
            metadata = current.lstat()
        except FileNotFoundError:
            break
        if _is_reparse_point(current):
            raise ValueError("Artifact path contains a reparse point.")
        if index < len(parts) - 1 and not stat.S_ISDIR(metadata.st_mode):
            raise ValueError("Artifact path contains a non-directory ancestor.")
    return candidate


def orphan_artifact_files(
    connection: sqlite3.Connection,
    workspace: Workspace,
    project_id: str,
) -> tuple[dict[str, Any], ...]:
    root = workspace.project_dir(project_id) / "artifacts"
    current = workspace.root
    for part in ("projects", project_id, "artifacts"):
        current = current / part
        try:
            metadata = current.lstat()
        except FileNotFoundError:
            return ()
        if _is_reparse_point(current) or not stat.S_ISDIR(metadata.st_mode):
            raise ValueError("Project artifact directory is not a safe directory.")

    references = referenced_paths(connection)
    found: list[dict[str, Any]] = []

    def fail(error: OSError) -> None:
        raise error

    for current_root, directory_names, file_names in os.walk(root, followlinks=False, onerror=fail):
        current_path = Path(current_root)
        safe_directories: list[str] = []
        for name in directory_names:
            child = current_path / name
            try:
                metadata = child.lstat()
            except FileNotFoundError:
                continue
            if not _is_reparse_point(child) and stat.S_ISDIR(metadata.st_mode):
                safe_directories.append(name)
        directory_names[:] = safe_directories
        if "data.parquet" not in file_names:
            continue
        path = current_path / "data.parquet"
        try:
            metadata = path.lstat()
        except FileNotFoundError:
            continue
        if _is_reparse_point(path) or not stat.S_ISREG(metadata.st_mode):
            continue
        relative_path = path.relative_to(workspace.root).as_posix()
        parts = PurePosixPath(relative_path).parts
        if len(parts) != 6 or parts[3] not in _ARTIFACT_KINDS:
            continue
        if canonical_path_key(relative_path) in references:
            continue
        found.append(
            {
                "stored_rel_path": relative_path,
                "size_bytes": int(metadata.st_size),
                "canonical_path_key": canonical_path_key(relative_path),
            }
        )
    return tuple(sorted(found, key=lambda row: str(row["canonical_path_key"])))


def unlink_artifact_file(
    workspace: Workspace,
    project_id: str,
    relative_path: str,
    *,
    expected_size_bytes: int | None = None,
    expected_sha256: str | None = None,
) -> None:
    """Delete one validated artifact without following reparse points or path escapes.

    Windows deletion is performed through a validated file handle while all ancestor
    directory handles are held without delete sharing. Other platforms use pinned
    directory descriptors and no-follow opens; the unlink is relative to the pinned
    artifact directory and never follows the final entry.
    """
    if (expected_size_bytes is None) != (expected_sha256 is None):
        raise ValueError("Artifact integrity metadata must be supplied together.")
    if expected_size_bytes is not None and (
        type(expected_size_bytes) is not int
        or expected_size_bytes < 0
        or type(expected_sha256) is not str
        or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256)
    ):
        raise ValueError("Artifact integrity metadata is invalid.")
    path = safe_artifact_path(workspace, project_id, relative_path)
    parts = PurePosixPath(relative_path).parts
    if os.name == "nt":
        _unlink_windows_by_handle(
            workspace,
            parts,
            path,
            expected_size_bytes=expected_size_bytes,
            expected_sha256=expected_sha256,
        )
    elif os.name == "posix":
        _unlink_posix_by_directory_fd(
            workspace,
            parts,
            expected_size_bytes=expected_size_bytes,
            expected_sha256=expected_sha256,
        )
    else:
        raise DeletionUnsupportedError("Safe artifact deletion is unsupported on this platform.")


def _unlink_posix_by_directory_fd(
    workspace: Workspace,
    parts: tuple[str, ...],
    *,
    expected_size_bytes: int | None,
    expected_sha256: str | None,
) -> None:
    directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0)
    no_follow = getattr(os, "O_NOFOLLOW", 0)
    descriptors: list[int] = []
    try:
        try:
            current = os.open(workspace.root, directory_flags | no_follow)
        except FileNotFoundError:
            return
        descriptors.append(current)
        for part in parts[:-1]:
            try:
                current = os.open(part, directory_flags | no_follow, dir_fd=current)
            except FileNotFoundError:
                return
            metadata = os.fstat(current)
            if not stat.S_ISDIR(metadata.st_mode):
                raise ValueError("Artifact path contains a non-directory ancestor.")
            descriptors.append(current)

        parent_fd = descriptors[-1]
        file_name = parts[-1]
        try:
            file_fd = os.open(
                file_name,
                os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | no_follow,
                dir_fd=parent_fd,
            )
        except FileNotFoundError:
            return
        except OSError as error:
            if error.errno == errno.ELOOP:
                raise ValueError("Artifact target is a symbolic link.") from error
            raise
        try:
            opened = os.fstat(file_fd)
            if not stat.S_ISREG(opened.st_mode):
                raise ValueError("Artifact target is not a regular file.")
            if expected_size_bytes is not None and expected_sha256 is not None:
                _verify_posix_file_digest(file_fd, expected_size_bytes, expected_sha256)
            named = os.stat(file_name, dir_fd=parent_fd, follow_symlinks=False)
            if not stat.S_ISREG(named.st_mode) or (named.st_dev, named.st_ino) != (
                opened.st_dev,
                opened.st_ino,
            ):
                raise ValueError("Artifact target changed during validation.")
            os.unlink(file_name, dir_fd=parent_fd)
        finally:
            os.close(file_fd)
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def _verify_posix_file_digest(
    descriptor: int, expected_size_bytes: int, expected_sha256: str
) -> None:
    digest = hashlib.sha256()
    size = 0
    while chunk := os.read(descriptor, _HASH_CHUNK_BYTES):
        digest.update(chunk)
        size += len(chunk)
    if size != expected_size_bytes or digest.hexdigest() != expected_sha256:
        raise ValueError("Artifact content does not match its pending metadata.")


def _windows_path(path: Path) -> str:
    absolute = os.path.abspath(str(path))
    if absolute.startswith("\\\\?\\"):
        return absolute
    if absolute.startswith("\\\\"):
        return "\\\\?\\UNC\\" + absolute.lstrip("\\")
    return "\\\\?\\" + absolute


def _normalize_windows_path(path: str) -> str:
    if path.startswith("\\\\?\\UNC\\"):
        path = "\\\\" + path[8:]
    elif path.startswith("\\\\?\\"):
        path = path[4:]
    return os.path.normcase(os.path.normpath(path))


def _windows_api() -> tuple[Any, Any]:
    if os.name != "nt":
        raise DeletionUnsupportedError("Windows handle deletion is unavailable.")
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = (
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    )
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.GetFileInformationByHandleEx.argtypes = (
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.LPVOID,
        wintypes.DWORD,
    )
    kernel32.GetFileInformationByHandleEx.restype = wintypes.BOOL
    kernel32.GetFinalPathNameByHandleW.argtypes = (
        wintypes.HANDLE,
        wintypes.LPWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
    )
    kernel32.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    kernel32.SetFileInformationByHandle.argtypes = (
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.LPVOID,
        wintypes.DWORD,
    )
    kernel32.SetFileInformationByHandle.restype = wintypes.BOOL
    return kernel32, wintypes


def _windows_handle_attributes(kernel32: Any, handle: Any, wintypes: Any) -> int:
    class FileAttributeTagInfo(ctypes.Structure):
        _fields_ = [("FileAttributes", wintypes.DWORD), ("ReparseTag", wintypes.DWORD)]

    info = FileAttributeTagInfo()
    if not kernel32.GetFileInformationByHandleEx(
        handle, 9, ctypes.byref(info), ctypes.sizeof(info)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    return int(info.FileAttributes)


def _windows_final_path(kernel32: Any, handle: Any) -> str:
    buffer = ctypes.create_unicode_buffer(32768)
    length = kernel32.GetFinalPathNameByHandleW(handle, buffer, len(buffer), 0)
    if length == 0 or length >= len(buffer):
        raise ctypes.WinError(ctypes.get_last_error())
    return buffer.value


def _windows_open_handle(
    kernel32: Any,
    wintypes: Any,
    path: Path,
    *,
    directory: bool,
) -> Any:
    file_read_attributes = 0x0080
    delete_access = 0x00010000
    share_read_write = 0x00000001 | 0x00000002  # Deliberately omit FILE_SHARE_DELETE.
    open_existing = 3
    open_reparse_point = 0x00200000
    backup_semantics = 0x02000000
    flags = open_reparse_point | (backup_semantics if directory else 0)
    generic_read = 0x80000000
    access = (
        file_read_attributes if directory else file_read_attributes | delete_access | generic_read
    )
    handle = kernel32.CreateFileW(
        _windows_path(path), access, share_read_write, None, open_existing, flags, None
    )
    invalid_handle = ctypes.c_void_p(-1).value
    if handle is None or int(handle) == invalid_handle:
        raise ctypes.WinError(ctypes.get_last_error())
    return handle


def _windows_mark_handle_for_deletion(kernel32: Any, handle: Any, wintypes: Any) -> None:
    class FileDispositionInfoEx(ctypes.Structure):
        _fields_ = [("Flags", wintypes.DWORD)]

    # DuckDB/PyArrow may leave published Parquet files read-only. The EX form
    # applies deletion to this validated handle and explicitly permits that
    # attribute; it still does not follow or re-resolve the pathname.
    disposition_ex = FileDispositionInfoEx(0x00000001 | 0x00000010)
    if kernel32.SetFileInformationByHandle(
        handle, 21, ctypes.byref(disposition_ex), ctypes.sizeof(disposition_ex)
    ):
        return
    ex_error = ctypes.WinError(ctypes.get_last_error())
    if getattr(ex_error, "winerror", None) not in {1, 50, 87}:
        raise ex_error

    # Older Windows/filesystem combinations may not support the EX class.
    # The legacy operation remains handle-based and therefore safe, but it
    # cannot remove read-only files; that case is reported as a retryable
    # cleanup failure by the caller.
    class FileDispositionInfo(ctypes.Structure):
        _fields_ = [("DeleteFile", ctypes.c_ubyte)]

    disposition = FileDispositionInfo(1)
    if not kernel32.SetFileInformationByHandle(
        handle, 4, ctypes.byref(disposition), ctypes.sizeof(disposition)
    ):
        error = ctypes.WinError(ctypes.get_last_error())
        if getattr(error, "winerror", None) in {1, 50, 87}:
            raise DeletionUnsupportedError(
                "This Windows filesystem does not support safe handle deletion."
            ) from error
        raise error


def _unlink_windows_by_handle(
    workspace: Workspace,
    parts: tuple[str, ...],
    _path: Path,
    *,
    expected_size_bytes: int | None,
    expected_sha256: str | None,
) -> None:
    kernel32, wintypes = _windows_api()
    file_attribute_directory = 0x0010
    handles: list[Any] = []
    try:
        directories = [workspace.root]
        directories.extend(
            workspace.root.joinpath(*parts[:index]) for index in range(1, len(parts))
        )
        for directory_path in directories:
            try:
                handle = _windows_open_handle(kernel32, wintypes, directory_path, directory=True)
            except OSError as error:
                if getattr(error, "winerror", None) in {2, 3}:
                    return
                raise
            handles.append(handle)
            attributes = _windows_handle_attributes(kernel32, handle, wintypes)
            if (
                attributes & (_FILE_ATTRIBUTE_REPARSE_POINT)
                or not attributes & file_attribute_directory
            ):
                raise ValueError("Artifact ancestor is not a safe directory.")
            actual = _normalize_windows_path(_windows_final_path(kernel32, handle))
            expected = _normalize_windows_path(str(directory_path))
            if actual != expected:
                raise ValueError("Artifact ancestor changed during validation.")

        target = workspace.root.joinpath(*parts)
        try:
            file_handle = _windows_open_handle(kernel32, wintypes, target, directory=False)
        except OSError as error:
            if getattr(error, "winerror", None) in {2, 3}:
                return
            raise
        handles.append(file_handle)
        attributes = _windows_handle_attributes(kernel32, file_handle, wintypes)
        if attributes & _FILE_ATTRIBUTE_REPARSE_POINT or attributes & file_attribute_directory:
            raise ValueError("Artifact target is not a regular file.")
        actual = _normalize_windows_path(_windows_final_path(kernel32, file_handle))
        expected = _normalize_windows_path(str(target))
        if actual != expected:
            raise ValueError("Artifact target changed during validation.")
        if expected_size_bytes is not None and expected_sha256 is not None:
            _verify_windows_file_digest(
                kernel32, wintypes, file_handle, expected_size_bytes, expected_sha256
            )
        _windows_mark_handle_for_deletion(kernel32, file_handle, wintypes)
    finally:
        if os.name == "nt":
            from ctypes import wintypes

            for handle in reversed(handles):
                kernel32.CloseHandle(wintypes.HANDLE(handle))


def _verify_windows_file_digest(
    kernel32: Any,
    wintypes: Any,
    handle: Any,
    expected_size_bytes: int,
    expected_sha256: str,
) -> None:
    kernel32.ReadFile.argtypes = (
        wintypes.HANDLE,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPVOID,
    )
    kernel32.ReadFile.restype = wintypes.BOOL
    digest = hashlib.sha256()
    size = 0
    buffer = ctypes.create_string_buffer(_HASH_CHUNK_BYTES)
    bytes_read = wintypes.DWORD()
    while True:
        bytes_read.value = 0
        if not kernel32.ReadFile(
            handle,
            buffer,
            _HASH_CHUNK_BYTES,
            ctypes.byref(bytes_read),
            None,
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        if bytes_read.value == 0:
            break
        digest.update(buffer.raw[: bytes_read.value])
        size += int(bytes_read.value)
    if size != expected_size_bytes or digest.hexdigest() != expected_sha256:
        raise ValueError("Artifact content does not match its pending metadata.")
