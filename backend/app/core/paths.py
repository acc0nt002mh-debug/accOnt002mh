from __future__ import annotations

import os
import re
import stat
import unicodedata
from collections.abc import Mapping
from pathlib import Path, PureWindowsPath

_WINDOWS_INVALID = frozenset('<>:"/\\|?*')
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
