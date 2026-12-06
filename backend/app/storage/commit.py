from __future__ import annotations

import os
import stat
import time
from dataclasses import dataclass
from pathlib import Path

_WINDOWS_SHARING_ERRORS = frozenset({5, 32, 33})


class StagedCommitFinalizationError(OSError):
    """A final hard link was created, but the staged commit could not finish."""

    def __init__(self, final_path: Path) -> None:
        super().__init__("The staged source could not be finalized.")
        self.final_path = final_path


def _is_windows_sharing_violation(error: OSError) -> bool:
    return os.name == "nt" and getattr(error, "winerror", None) in _WINDOWS_SHARING_ERRORS


@dataclass(frozen=True, slots=True)
class StagedCommit:
    """Atomically move one closed staged file to its final workspace path."""

    stage_path: Path
    attempts: int = 5
    initial_delay_seconds: float = 0.025

    def __post_init__(self) -> None:
        if self.attempts < 1:
            raise ValueError("attempts must be at least one.")
        if self.initial_delay_seconds < 0:
            raise ValueError("initial_delay_seconds must be non-negative.")

    def finalize(self, final_path: Path) -> Path:
        if not self.stage_path.is_file():
            raise FileNotFoundError("The staged source file is unavailable.")
        final_path.parent.mkdir(parents=True, exist_ok=True)
        if final_path.exists():
            raise FileExistsError("A file already exists at the final source path.")

        for attempt in range(self.attempts):
            try:
                # Staging and final paths live under one workspace root. A hard link
                # creates the final name atomically and fails if it already exists;
                # os.replace() could overwrite an immutable file in a race.
                os.link(self.stage_path, final_path)
            except OSError as error:
                if not _is_windows_sharing_violation(error) or attempt + 1 == self.attempts:
                    raise
                time.sleep(self.initial_delay_seconds * (2**attempt))
            else:
                try:
                    # Windows refuses to unlink a read-only name. The final name is
                    # a hard link to the same file, so clear the bit, remove the
                    # staging name, then restore read-only mode on the committed name.
                    os.chmod(self.stage_path, stat.S_IREAD | stat.S_IWRITE)
                    self.stage_path.unlink()
                    os.chmod(final_path, stat.S_IREAD)
                    return final_path
                except Exception as error:
                    # The caller owns database reference checks and compensating
                    # cleanup. Preserve the fact that this attempt created the link.
                    raise StagedCommitFinalizationError(final_path) from error
        raise RuntimeError("The staged source could not be finalized.")
