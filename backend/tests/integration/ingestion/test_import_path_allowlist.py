from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from app.core.paths import ImportPathNotAllowedError, resolve_allowed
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

    assert (
        resolve_import_source(
            ImportPathIn(root_id="samples", relative_path="nested/data.csv"),
            {"samples": root},
            max_bytes=100,
        )
        == source.resolve()
    )
    with pytest.raises(ImportPathNotAllowedError):
        resolve_import_source(
            ImportPathIn(root_id="outside", relative_path="nested/data.csv"),
            {"samples": root},
            max_bytes=100,
        )
    with pytest.raises(ImportPathNotAllowedError):
        resolve_import_source(
            ImportPathIn(root_id="samples", relative_path="../secret.csv"),
            {"samples": root},
            max_bytes=100,
        )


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
            resolve_allowed("samples", "linked/private.csv", {"samples": root})
        assert external.read_bytes() == b"private source"
    finally:
        if os.name == "nt" and not link.is_symlink():
            os.rmdir(link)
        else:
            link.unlink(missing_ok=True)
