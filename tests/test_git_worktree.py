import subprocess
import unittest
from pathlib import Path

from agent_console.adapters.output.git_worktree import GitWorktreeAdapter


class RecordingRunner:
    def __init__(self, results=None) -> None:
        self.commands = []
        self.results = list(results or [])

    def __call__(self, command, **kwargs):
        self.commands.append((list(command), kwargs))
        if self.results:
            return self.results.pop(0)
        return subprocess.CompletedProcess(command, 0, "", "")


class GitWorktreeAdapterTest(unittest.TestCase):
    def test_validates_branch_then_creates_worktree_without_shell(self) -> None:
        runner = RecordingRunner(
            [
                subprocess.CompletedProcess([], 0, "", ""),
                subprocess.CompletedProcess([], 0, "", ""),
                subprocess.CompletedProcess([], 1, "", ""),
                subprocess.CompletedProcess([], 0, "", ""),
            ]
        )
        adapter = GitWorktreeAdapter(runner=runner)

        adapter.create(Path("/project"), Path("/worktrees/feature"), "agent/feature")

        self.assertEqual(
            [call[0] for call in runner.commands],
            [
                [
                    "git",
                    "-C",
                    "/project",
                    "check-ref-format",
                    "--branch",
                    "agent/feature",
                ],
                [
                    "git",
                    "-C",
                    "/project",
                    "rev-parse",
                    "--git-dir",
                ],
                [
                    "git",
                    "-C",
                    "/project",
                    "show-ref",
                    "--verify",
                    "--quiet",
                    "refs/heads/agent/feature",
                ],
                [
                    "git",
                    "-C",
                    "/project",
                    "worktree",
                    "add",
                    "-b",
                    "agent/feature",
                    "/worktrees/feature",
                ],
            ],
        )
        self.assertTrue(all(call[1]["capture_output"] for call in runner.commands))

    def test_rejects_existing_branch_during_non_mutating_validation(self) -> None:
        runner = RecordingRunner(
            [
                subprocess.CompletedProcess([], 0, "", ""),
                subprocess.CompletedProcess([], 0, "", ""),
                subprocess.CompletedProcess([], 0, "", ""),
            ]
        )

        with self.assertRaisesRegex(ValueError, "branch already exists"):
            GitWorktreeAdapter(runner=runner).validate_create(
                Path("/project"), Path("/new-worktree"), "existing"
            )

        self.assertFalse(any("worktree" in command for command, _ in runner.commands))

    def test_rejects_existing_path_before_git(self) -> None:
        runner = RecordingRunner()
        adapter = GitWorktreeAdapter(runner=runner)

        with self.assertRaisesRegex(ValueError, "already exists"):
            adapter.create(Path("/project"), Path("/tmp"), "feature")

        self.assertEqual(runner.commands, [])

    def test_preserves_git_error_detail(self) -> None:
        runner = RecordingRunner(
            [subprocess.CompletedProcess([], 1, "", "fatal: invalid branch")]
        )

        with self.assertRaisesRegex(ValueError, "fatal: invalid branch"):
            GitWorktreeAdapter(runner=runner).create(
                Path("/project"), Path("/new-worktree"), "bad branch"
            )

    def test_translates_missing_git_to_cli_error(self) -> None:
        def missing_git(*_args, **_kwargs):
            raise FileNotFoundError("git")

        with self.assertRaisesRegex(ValueError, "git executable was not found"):
            GitWorktreeAdapter(runner=missing_git).create(
                Path("/project"), Path("/new-worktree"), "feature"
            )


if __name__ == "__main__":
    unittest.main()
