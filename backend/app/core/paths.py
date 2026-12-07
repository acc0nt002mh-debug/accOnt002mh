from __future__ import annotations

import importlib
import ntpath
import os
import re
import stat
import sys
import unicodedata
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any, BinaryIO, cast

_WINDOWS_INVALID = frozenset('<>:"/\\|?*')
_DARWIN_MAXPATHLEN = 1024
_WINDOWS_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{number}" for number in range(1, 10)}
    | {f"LPT{number}" for number in range(1, 10)}
)


class UnsafePathError(ValueError):
    pass


class ImportPathNotAllowedError(ValueError):
    pass


class ImportFileNotFoundError(FileNotFoundError):
    pass


class ImportFileTooLargeError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class OpenedAllowedFile:
    stream: BinaryIO
    size_bytes: int


def _path_text(value: str | os.PathLike[str]) -> str:
    result = os.fspath(value)
    if not isinstance(result, str) or not result or "\x00" in result:
        raise UnsafePathError("A non-empty text path is required.")
    return result


def _relative_parts(value: str) -> tuple[str, ...]:
    windows_path = PureWindowsPath(value)
    if (
        value.startswith(("/", "\\"))
        or Path(value).is_absolute()
        or windows_path.is_absolute()
        or bool(windows_path.drive)
        or ":" in value
    ):
        raise UnsafePathError("Absolute paths and alternate data streams are not allowed.")
    parts = tuple(part for part in re.split(r"[\\/]", value) if part not in ("", "."))
    if not parts or any(part == ".." for part in parts):
        raise UnsafePathError("Path traversal is not allowed.")
    return parts


def safe_join(root: str | os.PathLike[str], *parts: str | os.PathLike[str]) -> Path:
    root_path = Path(root).expanduser().resolve()
    candidate = root_path
    for part in parts:
        text = _path_text(part)
        candidate = candidate.joinpath(*_relative_parts(text))
    resolved = candidate.resolve(strict=False)
    if not resolved.is_relative_to(root_path):
        raise UnsafePathError("The path must remain inside its root.")
    return resolved


def _validated_import_path(
    root_id: str,
    relative_path: str,
    roots: Mapping[str, str | os.PathLike[str]],
    max_bytes: int | None,
) -> tuple[Path, tuple[str, ...]]:
    if max_bytes is not None and (type(max_bytes) is not int or max_bytes < 0):
        raise ValueError("max_bytes must be a non-negative integer.")
    if root_id not in roots:
        raise ImportPathNotAllowedError("The configured import root is not available.")
    try:
        parts = _relative_parts(_path_text(relative_path))
        root = Path(roots[root_id]).expanduser().resolve(strict=True)
    except (OSError, RuntimeError, UnsafePathError, TypeError, ValueError) as exc:
        raise ImportPathNotAllowedError("The import path is not allowed.") from exc
    if not root.is_dir():
        raise ImportPathNotAllowedError("The configured import root is not a directory.")
    return root, parts


def _is_path_beneath(root: Path, candidate: Path) -> bool:
    try:
        return os.path.commonpath((str(root), str(candidate))) == str(root)
    except ValueError:
        return False


def _posix_handle_path(descriptor: int) -> Path:
    if sys.platform.startswith("linux"):
        try:
            value = os.readlink(f"/proc/self/fd/{descriptor}")
        except OSError as exc:
            raise ImportPathNotAllowedError(
                "Secure local import is unavailable on this system."
            ) from exc
        if value.endswith(" (deleted)"):
            raise ImportPathNotAllowedError("The opened import file is no longer in its root.")
        return Path(value)
    if sys.platform == "darwin":
        import fcntl

        try:
            value = fcntl.fcntl(
                descriptor,
                fcntl.F_GETPATH,
                b"\0" * _DARWIN_MAXPATHLEN,
            )
        except (OSError, ValueError) as exc:
            raise ImportPathNotAllowedError(
                "Secure local import is unavailable on this system."
            ) from exc
        return Path(value.split(b"\0", 1)[0].decode("utf-8"))
    raise ImportPathNotAllowedError("Secure local import is unavailable on this system.")


def _open_posix_allowed_file(
    root: Path,
    parts: tuple[str, ...],
    max_bytes: int | None,
) -> tuple[int, int]:
    nofollow_flag = getattr(os, "O_NOFOLLOW", None)
    directory_flag = getattr(os, "O_DIRECTORY", None)
    if (
        not isinstance(nofollow_flag, int)
        or not isinstance(directory_flag, int)
        or os.open not in os.supports_dir_fd
    ):
        raise ImportPathNotAllowedError("Secure local import is unavailable on this system.")
    base_flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0)
    directory_flags = base_flags | directory_flag | nofollow_flag
    directory_fds: list[int] = []
    file_fd: int | None = None
    try:
        if not root.is_absolute() or not root.anchor:
            raise ImportPathNotAllowedError("The configured import root is not absolute.")
        directory_fd = os.open(root.anchor, directory_flags)
        directory_fds.append(directory_fd)
        for component in root.parts[1:]:
            directory_fd = os.open(component, directory_flags, dir_fd=directory_fds[-1])
            if not stat.S_ISDIR(os.fstat(directory_fd).st_mode):
                os.close(directory_fd)
                raise ImportPathNotAllowedError("The configured import root is not a directory.")
            directory_fds.append(directory_fd)

        root_handle_path = _posix_handle_path(directory_fds[-1])
        if root_handle_path != root:
            raise ImportPathNotAllowedError("The configured import root changed during opening.")

        for component in parts[:-1]:
            directory_fd = os.open(component, directory_flags, dir_fd=directory_fds[-1])
            if not stat.S_ISDIR(os.fstat(directory_fd).st_mode):
                os.close(directory_fd)
                raise ImportPathNotAllowedError("The import path is not a regular file path.")
            directory_fds.append(directory_fd)

        file_flags = base_flags | nofollow_flag | getattr(os, "O_NONBLOCK", 0)
        file_fd = os.open(parts[-1], file_flags, dir_fd=directory_fds[-1])
        metadata = os.fstat(file_fd)
        if not stat.S_ISREG(metadata.st_mode):
            raise ImportPathNotAllowedError("The import path must identify a regular file.")
        if max_bytes is not None and metadata.st_size > max_bytes:
            raise ImportFileTooLargeError("The requested import file exceeds the configured limit.")

        opened_path = _posix_handle_path(file_fd)
        if not _is_path_beneath(root, opened_path) or opened_path == root:
            raise ImportPathNotAllowedError(
                "The opened import file is outside its configured root."
            )
        result_fd = file_fd
        file_fd = None
        return result_fd, int(metadata.st_size)
    finally:
        if file_fd is not None:
            os.close(file_fd)
        for descriptor in reversed(directory_fds):
            os.close(descriptor)


def _normal_windows_path(value: str) -> str:
    if value.startswith("\\\\?\\UNC\\"):
        value = "\\\\" + value[8:]
    elif value.startswith("\\\\?\\"):
        value = value[4:]
    # Keep component casing: Windows directories can opt into case-sensitive
    # lookup, so normcase() would make a sibling such as `ImportRoot` appear to
    # contain `importroot` when the two names identify different directories.
    normalized = ntpath.normpath(value)
    _, tail = ntpath.splitdrive(normalized)
    if tail not in ("\\", "/"):
        normalized = normalized.rstrip("\\/")
    return normalized


def _windows_path_is_beneath(root: str, candidate: str) -> bool:
    root_drive, root_tail = ntpath.splitdrive(_normal_windows_path(root))
    candidate_drive, candidate_tail = ntpath.splitdrive(_normal_windows_path(candidate))
    if len(root_drive) == 2 and root_drive[1] == ":":
        same_drive = root_drive.casefold() == candidate_drive.casefold()
    else:
        # Treat UNC server/share and volume names conservatively. A spelling
        # difference should fail closed rather than broaden the allow-list.
        same_drive = root_drive == candidate_drive
    if not same_drive:
        return False

    root_parts = tuple(part for part in root_tail.split("\\") if part)
    candidate_parts = tuple(part for part in candidate_tail.split("\\") if part)
    return (
        len(candidate_parts) > len(root_parts) and candidate_parts[: len(root_parts)] == root_parts
    )


def _windows_handle_path(descriptor: int) -> str:
    ctypes = cast(Any, importlib.import_module("ctypes"))
    msvcrt = cast(Any, importlib.import_module("msvcrt"))
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    get_final_path = kernel32.GetFinalPathNameByHandleW
    get_final_path.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
    get_final_path.restype = wintypes.DWORD
    handle = wintypes.HANDLE(msvcrt.get_osfhandle(descriptor))
    capacity = 512
    while capacity <= 32768:
        buffer = ctypes.create_unicode_buffer(capacity)
        length = get_final_path(handle, buffer, capacity, 0)
        if length == 0:
            raise OSError(ctypes.get_last_error(), "Could not verify the opened import handle.")
        if length < capacity:
            return cast(str, buffer.value)
        capacity = length + 1
    raise OSError("The opened import handle path is too long to verify.")


def _open_windows_allowed_file(
    root: Path,
    parts: tuple[str, ...],
    max_bytes: int | None,
) -> tuple[int, int]:
    candidate = root.joinpath(*parts)
    try:
        descriptor = os.open(candidate, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except FileNotFoundError as exc:
        raise ImportFileNotFoundError("The requested import file was not found.") from exc
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise ImportPathNotAllowedError("The import path must identify a regular file.")
        if max_bytes is not None and metadata.st_size > max_bytes:
            raise ImportFileTooLargeError("The requested import file exceeds the configured limit.")
        root_path = str(root)
        opened_path = _windows_handle_path(descriptor)
        if not _windows_path_is_beneath(root_path, opened_path):
            raise ImportPathNotAllowedError(
                "The opened import file is outside its configured root."
            )
        return descriptor, int(metadata.st_size)
    except BaseException:
        os.close(descriptor)
        raise


@contextmanager
def open_allowed_file(
    root_id: str,
    relative_path: str,
    roots: Mapping[str, str | os.PathLike[str]],
    *,
    max_bytes: int | None = None,
) -> Iterator[OpenedAllowedFile]:
    """Open and verify the actual file handle before exposing it to an importer."""
    root, parts = _validated_import_path(root_id, relative_path, roots, max_bytes)
    try:
        if os.name == "nt":
            descriptor, size_bytes = _open_windows_allowed_file(root, parts, max_bytes)
        elif os.name == "posix":
            descriptor, size_bytes = _open_posix_allowed_file(root, parts, max_bytes)
        else:
            raise ImportPathNotAllowedError("Secure local import is unavailable on this system.")
    except (ImportPathNotAllowedError, ImportFileTooLargeError, ImportFileNotFoundError):
        raise
    except FileNotFoundError:
        raise ImportFileNotFoundError("The requested import file was not found.") from None
    except OSError:
        raise ImportPathNotAllowedError("The import path is not allowed.") from None

    stream = os.fdopen(descriptor, "rb")
    try:
        yield OpenedAllowedFile(stream=stream, size_bytes=size_bytes)
    finally:
        stream.close()


def sanitise_filename(name: str, *, max_length: int = 200) -> str:
    if type(name) is not str:
        raise TypeError("The filename must be text.")
    if type(max_length) is not int or max_length < 1:
        raise ValueError("max_length must be a positive integer.")

    normalized = unicodedata.normalize("NFC", name)
    characters: list[str] = []
    for character in normalized:
        category = unicodedata.category(character)
        characters.append("_" if character in _WINDOWS_INVALID or category == "Cc" else character)
    safe_name = "".join(characters).strip().rstrip(" .") or "source"

    def is_reserved(value: str) -> bool:
        device_name = value.split(".", 1)[0].rstrip(" .").upper()
        return device_name in _WINDOWS_RESERVED

    if is_reserved(safe_name):
        safe_name = f"_{safe_name}"
    if len(safe_name) > max_length:
        suffix = Path(safe_name).suffix
        if suffix and len(suffix) < max_length:
            safe_name = safe_name[: max_length - len(suffix)] + suffix
        else:
            safe_name = safe_name[:max_length]
    safe_name = safe_name.rstrip(" .") or "source"[:max_length]
    if is_reserved(safe_name):
        safe_name = f"_{safe_name}"[:max_length]
    return safe_name


def resolve_allowed(
    root_id: str,
    relative_path: str,
    roots: Mapping[str, str | os.PathLike[str]],
    *,
    max_bytes: int | None = None,
) -> Path:
    """Validate a path for display/testing; file IO must use :func:`open_allowed_file`."""
    root, parts = _validated_import_path(root_id, relative_path, roots, max_bytes)

    try:
        candidate = root.joinpath(*parts).resolve(strict=True)
    except (FileNotFoundError, NotADirectoryError) as exc:
        raise ImportFileNotFoundError("The requested import file was not found.") from exc
    except (OSError, RuntimeError) as exc:
        raise ImportPathNotAllowedError("The import path is not allowed.") from exc
    if not candidate.is_relative_to(root):
        raise ImportPathNotAllowedError("The import path is outside the configured root.")

    try:
        metadata = candidate.stat()
    except (OSError, RuntimeError) as exc:
        raise ImportFileNotFoundError("The requested import file was not found.") from exc
    if not stat.S_ISREG(metadata.st_mode) or not os.access(candidate, os.R_OK):
        raise ImportPathNotAllowedError("The import path must identify a readable regular file.")
    if max_bytes is not None and metadata.st_size > max_bytes:
        raise ImportFileTooLargeError("The requested import file exceeds the configured limit.")
    return candidate
