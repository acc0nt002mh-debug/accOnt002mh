from __future__ import annotations

import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

from app.core.paths import (
    ImportFileNotFoundError,
    ImportFileTooLargeError,
    ImportPathNotAllowedError,
    UnsafePathError,
    resolve_allowed,
    safe_join,
    sanitise_filename,
)


def test_darwin_handle_path_uses_f_getpath_with_maxpathlen_buffer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core import paths

    requested: dict[str, int] = {}
    path_bytes = b"/tmp/allowed/file.csv\0"
    fake_fcntl = types.ModuleType("fcntl")
    fake_fcntl.F_GETPATH = 50

    def get_path(descriptor: int, command: int, buffer: bytes) -> bytes:
        requested.update(descriptor=descriptor, command=command, buffer_size=len(buffer))
        return path_bytes + bytes(len(buffer) - len(path_bytes))

    fake_fcntl.fcntl = get_path
    monkeypatch.setitem(sys.modules, "fcntl", fake_fcntl)
    monkeypatch.setattr(paths.sys, "platform", "darwin")

    assert paths._posix_handle_path(17) == Path("/tmp/allowed/file.csv")
    assert requested == {"descriptor": 17, "command": 50, "buffer_size": 1024}


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("folder\\..\\secret.csv", "folder_.._secret.csv"),
        ("folder/secret.csv", "folder_secret.csv"),
        ("report.csv. ", "report.csv"),
        ("line\nbreak.csv", "line_break.csv"),
        ("CON.txt", "_CON.txt"),
        ("lpt9", "_lpt9"),
        ("secret.csv:payload", "secret.csv_payload"),
        ("данные-測定.csv", "данные-測定.csv"),
        ("", "source"),
    ],
)
def test_sanitise_filename_corpus(raw: str, expected: str) -> None:
    result = sanitise_filename(raw)
    assert result == expected
    assert len(result) <= 200
    assert not any(character in result for character in '<>:"/\\|?*')
    assert not result.endswith((" ", "."))


def test_sanitise_filename_is_bounded_and_keeps_a_short_extension() -> None:
    result = sanitise_filename("a" * 300 + ".csv", max_length=24)
    assert len(result) <= 24
    assert result.endswith(".csv")


@pytest.mark.parametrize(
    "part",
    [
        "..",
        "folder/../secret.csv",
        "folder\\..\\secret.csv",
        "C:\\secret.csv",
        "C:secret.csv",
        "\\\\server\\share\\x.csv",
        "//server/share/x.csv",
        "file.csv:stream",
    ],
)
def test_safe_join_rejects_escape_absolute_and_ads_parts(tmp_path: Path, part: str) -> None:
    with pytest.raises(UnsafePathError):
        safe_join(tmp_path / "root", part)


def test_safe_join_resolves_inside_root(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    result = safe_join(root, "sub\\folder", "данные.csv")
    assert result == root / "sub" / "folder" / "данные.csv"
    assert result.is_relative_to(root.resolve())


def test_resolve_allowed_reads_relative_unicode_path_and_enforces_size(tmp_path: Path) -> None:
    root = tmp_path / "allowed"
    source = root / "данные" / "measurements.csv"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"a,b\n1,2\n")
    roots = {"samples": root}

    assert resolve_allowed("samples", "данные/measurements.csv", roots) == source.resolve()
    assert resolve_allowed("samples", "данные\\measurements.csv", roots) == source.resolve()
    with pytest.raises(ImportFileTooLargeError):
        resolve_allowed("samples", "данные/measurements.csv", roots, max_bytes=2)


@pytest.mark.parametrize(
    "relative_path",
    [
        "../outside.csv",
        "..\\outside.csv",
        "C:\\outside.csv",
        "C:outside.csv",
        "\\\\server\\share\\outside.csv",
        "//server/share/outside.csv",
        "folder/file.csv:stream",
    ],
)
def test_resolve_allowed_rejects_traversal_unc_drive_and_ads(
    tmp_path: Path, relative_path: str
) -> None:
    root = tmp_path / "allowed"
    root.mkdir()
    with pytest.raises(ImportPathNotAllowedError):
        resolve_allowed("samples", relative_path, {"samples": root})


def test_resolve_allowed_rejects_unknown_root_missing_and_non_regular_files(tmp_path: Path) -> None:
    root = tmp_path / "allowed"
    root.mkdir()
    with pytest.raises(ImportPathNotAllowedError):
        resolve_allowed("unknown", "file.csv", {"samples": root})
    with pytest.raises(ImportFileNotFoundError):
        resolve_allowed("samples", "missing.csv", {"samples": root})
    with pytest.raises(ImportPathNotAllowedError):
        resolve_allowed("samples", ".", {"samples": root})


def _create_directory_link(link: Path, target: Path) -> bool:
    try:
        os.symlink(target, link, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        if os.name != "nt":
            return False
    escaped_link = str(link).replace("'", "''")
    escaped_target = str(target).replace("'", "''")
    command = (
        f"New-Item -ItemType Junction -Path '{escaped_link}' -Target '{escaped_target}' | Out-Null"
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        check=False,
        text=True,
    )
    return result.returncode == 0 and link.exists()


def test_resolve_allowed_rejects_symlink_or_junction_escape(tmp_path: Path) -> None:
    root = tmp_path / "allowed"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / "secret.csv").write_bytes(b"private")
    junction = root / "linked"
    if not _create_directory_link(junction, outside):
        pytest.skip("The environment cannot create a symlink or junction.")
    try:
        with pytest.raises(ImportPathNotAllowedError):
            resolve_allowed("samples", "linked/secret.csv", {"samples": root})
    finally:
        if os.name == "nt" and not junction.is_symlink():
            os.rmdir(junction)
        else:
            junction.unlink(missing_ok=True)
