from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from app.core.paths import ImportPathNotAllowedError
from app.ingestion.import_path import resolve_import_source
from app.ingestion.models import ImportPathIn


def test_path_import_resolver_requires_configured_root_and_relative_regular_file(
    tmp_path: Path,
) -> None:
    root = tmp_path / "allowed"
    root.mkdir()
    (root / "nested").mkdir()
    source = root / "nested" / "data.csv"
    source.write_bytes(b"a,b\n1,2\n")

    with resolve_import_source(
        ImportPathIn(root_id="samples", relative_path="nested/data.csv"),
        {"samples": root},
        max_bytes=100,
    ) as opened:
        assert opened.size_bytes == len(b"a,b\n1,2\n")
        assert opened.stream.read() == b"a,b\n1,2\n"
    with pytest.raises(ImportPathNotAllowedError):
        with resolve_import_source(
            ImportPathIn(root_id="outside", relative_path="nested/data.csv"),
            {"samples": root},
            max_bytes=100,
        ):
            pytest.fail("An unknown root must not yield a file handle.")
    with pytest.raises(ImportPathNotAllowedError):
        with resolve_import_source(
            ImportPathIn(root_id="samples", relative_path="../secret.csv"),
            {"samples": root},
            max_bytes=100,
        ):
            pytest.fail("A traversal path must not yield a file handle.")


def test_resolver_rejects_junction_escape_and_leaves_external_file_untouched(
    tmp_path: Path,
) -> None:
    root = tmp_path / "allowed"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    external = outside / "private.csv"
    external.write_bytes(b"private source")
    link = root / "linked"
    if os.name == "nt":
        escaped_link = str(link).replace("'", "''")
        escaped_target = str(outside).replace("'", "''")
        command = (
            f"New-Item -ItemType Junction -Path '{escaped_link}' "
            f"-Target '{escaped_target}' | Out-Null"
        )
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            check=False,
        )
        if result.returncode != 0:
            pytest.skip("The environment cannot create a directory junction.")
    else:
        try:
            link.symlink_to(outside, target_is_directory=True)
        except OSError:
            pytest.skip("The environment cannot create a directory symlink.")

    try:
        with pytest.raises(ImportPathNotAllowedError):
            with resolve_import_source(
                ImportPathIn(root_id="samples", relative_path="linked/private.csv"),
                {"samples": root},
                max_bytes=100,
            ):
                pytest.fail("A reparse-point escape must not yield a file handle.")
        assert external.read_bytes() == b"private source"
    finally:
        if os.name == "nt" and not link.is_symlink():
            os.rmdir(link)
        else:
            link.unlink(missing_ok=True)


@pytest.mark.skipif(os.name != "nt", reason="Windows case-sensitive directory behavior.")
def test_resolver_rejects_case_sensitive_sibling_junction_escape(tmp_path: Path) -> None:
    result = subprocess.run(
        ["fsutil.exe", "file", "setCaseSensitiveInfo", str(tmp_path), "enable"],
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.skip("The filesystem cannot enable case-sensitive directory entries.")

    root = tmp_path / "ImportRoot"
    outside = tmp_path / "importroot"
    root.mkdir()
    outside.mkdir()
    if os.path.samefile(root, outside):
        pytest.skip("The filesystem does not distinguish case-sensitive sibling names.")

    external = outside / "private.csv"
    external.write_bytes(b"synthetic private fixture")
    link = root / "linked"
    escaped_link = str(link).replace("'", "''")
    escaped_target = str(outside).replace("'", "''")
    command = (
        f"New-Item -ItemType Junction -Path '{escaped_link}' -Target '{escaped_target}' | Out-Null"
    )
    junction_result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        check=False,
    )
    if junction_result.returncode != 0:
        pytest.skip("The environment cannot create a directory junction.")

    try:
        with pytest.raises(ImportPathNotAllowedError):
            with resolve_import_source(
                ImportPathIn(root_id="samples", relative_path="linked/private.csv"),
                {"samples": root},
                max_bytes=100,
            ) as opened:
                opened.stream.read()
                pytest.fail("A case-sensitive sibling outside the import root was opened.")
        assert external.read_bytes() == b"synthetic private fixture"
    finally:
        if os.name == "nt" and not link.is_symlink():
            os.rmdir(link)
        else:
            link.unlink(missing_ok=True)
