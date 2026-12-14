from __future__ import annotations

import re
from pathlib import Path, PurePath

_PROJECT_ID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")


class Workspace:
    def __init__(self, root: Path | str) -> None:
        self.root = Path(root).expanduser().resolve()

    @property
    def database_path(self) -> Path:
        return self.root / "meta.sqlite3"

    @property
    def recovery_hold_path(self) -> Path:
        """Marker an offline restore process keeps present until recovery is complete."""
        return self.root / ".xadb-recovery-in-progress"

    def ensure_layout(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "projects").mkdir(exist_ok=True)
        (self.root / "logs" / "jobs").mkdir(parents=True, exist_ok=True)
        (self.root / "backups").mkdir(exist_ok=True)

    def project_dir(self, project_id: str) -> Path:
        if not _PROJECT_ID.fullmatch(project_id):
            raise ValueError("Project ID is invalid.")
        return self.root / "projects" / project_id

    def originals_dir(self, project_id: str) -> Path:
        return self.project_dir(project_id) / "originals"

    def staging_dir(self, project_id: str, attempt_id: str) -> Path:
        if not _PROJECT_ID.fullmatch(attempt_id):
            raise ValueError("Attempt ID is invalid.")
        return self.project_dir(project_id) / "staging" / attempt_id

    def versions_dir(self, project_id: str, version_id: str) -> Path:
        if not _PROJECT_ID.fullmatch(version_id):
            raise ValueError("Version ID is invalid.")
        return self.project_dir(project_id) / "versions" / version_id

    def artifacts_dir(self, project_id: str, kind: str, artifact_id: str) -> Path:
        if not kind or any(character in kind for character in ("/", "\\", ":")):
            raise ValueError("Artifact kind is invalid.")
        if not _PROJECT_ID.fullmatch(artifact_id):
            raise ValueError("Artifact ID is invalid.")
        return self.project_dir(project_id) / "artifacts" / kind / artifact_id

    def quarantine_dir(self, project_id: str) -> Path:
        return self.project_dir(project_id) / "quarantine"

    def project_ingestion_lock_path(self, project_id: str) -> Path:
        if not _PROJECT_ID.fullmatch(project_id):
            raise ValueError("Project ID is invalid.")
        return self.root / "locks" / "project-ingestion" / f"{project_id}.lock"

    def project_writer_lock_path(self, project_id: str) -> Path:
        if not _PROJECT_ID.fullmatch(project_id):
            raise ValueError("Project ID is invalid.")
        relative = f"locks/project-writers/{project_id}.lock"
        return self.resolve_relative(relative)

    def relative_path(self, path: Path | str) -> str:
        candidate = Path(path).resolve()
        if not candidate.is_relative_to(self.root):
            raise ValueError("Workspace paths must remain inside the workspace root.")
        return candidate.relative_to(self.root).as_posix()

    def resolve_relative(self, relative_path: str | PurePath) -> Path:
        relative = Path(relative_path)
        if relative.is_absolute():
            raise ValueError("Stored workspace paths must be relative.")
        candidate = (self.root / relative).resolve()
        if not candidate.is_relative_to(self.root):
            raise ValueError("Stored workspace paths must remain inside the workspace root.")
        return candidate
