from pathlib import Path
from typing import Protocol


class WorktreeCreator(Protocol):
    def validate_create(self, project: Path, worktree: Path, branch: str) -> None: ...

    def create(self, project: Path, worktree: Path, branch: str) -> None: ...
