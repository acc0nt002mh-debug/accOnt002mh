from __future__ import annotations

from pathlib import Path

import pytest

from app.storage.workspace import Workspace

_PROJECT_ID = "00000000000000000000000001"


def test_workspace_uses_meta_database_and_documented_layout(tmp_path: Path) -> None:
    workspace = Workspace(tmp_path / "workspace")

    workspace.ensure_layout()

    assert workspace.database_path == (tmp_path / "workspace" / "meta.sqlite3").resolve()
    assert (workspace.root / "projects").is_dir()
    assert (workspace.root / "logs" / "jobs").is_dir()
    assert (workspace.root / "backups").is_dir()
    assert workspace.project_dir(_PROJECT_ID) == workspace.root / "projects" / _PROJECT_ID
    assert workspace.originals_dir(_PROJECT_ID).name == "originals"


def test_workspace_stores_relative_posix_paths_and_resolves_them_safely(
    workspace: Workspace,
) -> None:
    path = workspace.project_dir(_PROJECT_ID) / "originals" / "file.csv"

    relative = workspace.relative_path(path)

    assert relative == f"projects/{_PROJECT_ID}/originals/file.csv"
    assert workspace.resolve_relative(relative) == path


@pytest.mark.parametrize(
    "relative",
    [Path("..") / "outside", Path("projects") / ".." / ".." / "escape", Path("/absolute")],
)
def test_workspace_rejects_absolute_or_escaping_paths(
    workspace: Workspace,
    relative: Path,
) -> None:
    with pytest.raises(ValueError):
        workspace.resolve_relative(relative)


def test_workspace_rejects_invalid_project_and_attempt_ids(workspace: Workspace) -> None:
    with pytest.raises(ValueError):
        workspace.project_dir("../escape")
    with pytest.raises(ValueError):
        workspace.staging_dir(_PROJECT_ID, "not-a-ulid")
