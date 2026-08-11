import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class CommandRunner(Protocol):
    def __call__(
        self,
        command: Sequence[str],
        *,
        check: bool,
        capture_output: bool,
        text: bool,
    ) -> subprocess.CompletedProcess[str]: ...


@dataclass(slots=True)
class GitWorktreeAdapter:
    executable: str = "git"
    runner: CommandRunner = subprocess.run

    def validate_create(self, project: Path, worktree: Path, branch: str) -> None:
        if not branch.strip():
            raise ValueError("worktree branch must not be empty")
        if worktree.exists():
            raise ValueError(f"new worktree path already exists: {worktree}")
        self._run(
            [
                self.executable,
                "-C",
                str(project),
                "check-ref-format",
                "--branch",
                branch,
            ],
            error_prefix="invalid worktree branch",
        )
        self._run(
            [self.executable, "-C", str(project), "rev-parse", "--git-dir"],
            error_prefix="project is not a Git repository",
        )
        branch_result = self._run_result(
            [
                self.executable,
                "-C",
                str(project),
                "show-ref",
                "--verify",
                "--quiet",
                f"refs/heads/{branch}",
            ]
        )
        if branch_result.returncode == 0:
            raise ValueError(f"worktree branch already exists: {branch}")
        if branch_result.returncode != 1:
            detail = (
                branch_result.stderr.strip()
                if branch_result.stderr
                else "unknown git error"
            )
            raise ValueError(f"worktree branch check failed: {detail}")

    def create(self, project: Path, worktree: Path, branch: str) -> None:
        self.validate_create(project, worktree, branch)
        self._run(
            [
                self.executable,
                "-C",
                str(project),
                "worktree",
                "add",
                "-b",
                branch,
                str(worktree),
            ],
            error_prefix="git worktree creation failed",
        )

    def _run(self, command: Sequence[str], *, error_prefix: str) -> None:
        result = self._run_result(command)
        if result.returncode != 0:
            detail = result.stderr.strip() if result.stderr else "unknown git error"
            raise ValueError(f"{error_prefix}: {detail}")

    def _run_result(self, command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        try:
            result = self.runner(command, check=False, capture_output=True, text=True)
        except FileNotFoundError as error:
            raise ValueError(
                f"git executable was not found: {self.executable}"
            ) from error
        return result
