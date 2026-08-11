import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

from agent_console.application.agent_provisioner import AgentProvisioner
from agent_console.application.ports.configuration import ConsoleConfiguration
from agent_console.domain.agent import AgentProvider, AgentSlot


class StaticLoader:
    def __init__(self, agents) -> None:
        self.configuration = ConsoleConfiguration(agents=tuple(agents), keys={})

    def load(self):
        return self.configuration


class RecordingStore:
    directory = Path("/config")

    def __init__(self, error: Exception | None = None) -> None:
        self.saved = []
        self.error = error

    def replace_empty_slot(self, agent):
        if self.error is not None:
            raise self.error
        self.saved.append(agent)

    def clear_slot(self, slot):
        raise AssertionError(f"unexpected clear: {slot}")

    @contextmanager
    def locked(self):
        yield


class RecordingSessions:
    def __init__(self) -> None:
        self.created = []
        self.stopped = []

    def create(self, session, working_directory, provider, slot):
        self.created.append((session, working_directory, provider, slot))

    def validate_create(self, session, provider, slot):
        del session, provider, slot

    def stop(self, session):
        self.stopped.append(session)


class RecordingWorktrees:
    def __init__(self) -> None:
        self.created = []

    def create(self, project, worktree, branch):
        self.created.append((project, worktree, branch))
        worktree.mkdir()

    def validate_create(self, project, worktree, branch):
        del project, worktree, branch


class AgentProvisionerTest(unittest.TestCase):
    def test_creates_session_then_saves_empty_slot(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            store = RecordingStore()
            sessions = RecordingSessions()
            provisioner = AgentProvisioner(
                StaticLoader(AgentSlot(number) for number in range(1, 6)),
                store,
                sessions,
            )

            agent = provisioner.create(2, AgentProvider.CLAUDE, project)

        self.assertEqual(agent.tmux_session, "agent-2")
        self.assertEqual(agent.project_path, project.resolve())
        self.assertEqual(
            sessions.created,
            [("agent-2", project.resolve(), AgentProvider.CLAUDE, 2)],
        )
        self.assertEqual(store.saved, [agent])

    def test_rejects_occupied_slot_before_session_creation(self) -> None:
        agents = [AgentSlot(number) for number in range(1, 6)]
        agents[1] = AgentSlot(2, AgentProvider.CODEX)
        sessions = RecordingSessions()
        provisioner = AgentProvisioner(StaticLoader(agents), RecordingStore(), sessions)

        with self.assertRaisesRegex(ValueError, "already occupied"):
            provisioner.create(2, AgentProvider.CLAUDE, Path("/tmp"))

        self.assertEqual(sessions.created, [])

    def test_uses_worktree_as_launch_directory(self) -> None:
        with (
            tempfile.TemporaryDirectory() as project_directory,
            tempfile.TemporaryDirectory() as worktree_directory,
        ):
            sessions = RecordingSessions()
            agent = AgentProvisioner(
                StaticLoader(AgentSlot(number) for number in range(1, 6)),
                RecordingStore(),
                sessions,
            ).create(
                4,
                AgentProvider.CODEX,
                Path(project_directory),
                worktree_path=Path(worktree_directory),
                tmux_session="feature-agent",
            )

        self.assertEqual(agent.worktree_path, Path(worktree_directory).resolve())
        self.assertEqual(sessions.created[0][1], Path(worktree_directory).resolve())

    def test_rolls_back_created_session_when_configuration_save_fails(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            sessions = RecordingSessions()
            provisioner = AgentProvisioner(
                StaticLoader(AgentSlot(number) for number in range(1, 6)),
                RecordingStore(OSError("disk full")),
                sessions,
            )

            with self.assertRaisesRegex(OSError, "disk full"):
                provisioner.create(5, AgentProvider.CODEX, Path(directory))

        self.assertEqual(sessions.stopped, ["agent-5"])

    def test_rejects_missing_project_or_worktree(self) -> None:
        provisioner = AgentProvisioner(
            StaticLoader(AgentSlot(number) for number in range(1, 6)),
            RecordingStore(),
            RecordingSessions(),
        )
        with self.assertRaisesRegex(ValueError, "project directory"):
            provisioner.create(1, AgentProvider.CODEX, Path("/missing/project"))

    def test_creates_new_worktree_before_launching_agent(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            project.mkdir()
            worktree = Path(directory) / "feature"
            worktrees = RecordingWorktrees()
            sessions = RecordingSessions()
            agent = AgentProvisioner(
                StaticLoader(AgentSlot(number) for number in range(1, 6)),
                RecordingStore(),
                sessions,
                worktrees,
            ).create(
                3,
                AgentProvider.CODEX,
                project,
                new_worktree_path=worktree,
                branch="agent/feature",
            )

        self.assertEqual(
            worktrees.created,
            [(project.resolve(), worktree.resolve(), "agent/feature")],
        )
        self.assertEqual(agent.worktree_path, worktree.resolve())
        self.assertEqual(sessions.created[0][1], worktree.resolve())

    def test_rejects_ambiguous_or_incomplete_worktree_options(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            provisioner = AgentProvisioner(
                StaticLoader(AgentSlot(number) for number in range(1, 6)),
                RecordingStore(),
                RecordingSessions(),
                RecordingWorktrees(),
            )
            with self.assertRaisesRegex(ValueError, "mutually exclusive"):
                provisioner.create(
                    1,
                    AgentProvider.CODEX,
                    project,
                    worktree_path=project,
                    new_worktree_path=project / "new",
                    branch="feature",
                )
            with self.assertRaisesRegex(ValueError, "must be used together"):
                provisioner.create(
                    1,
                    AgentProvider.CODEX,
                    project,
                    new_worktree_path=project / "new",
                )


if __name__ == "__main__":
    unittest.main()
