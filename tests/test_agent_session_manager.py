import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

from agent_console.application.agent_session_manager import AgentSessionManager
from agent_console.application.ports.configuration import ConsoleConfiguration
from agent_console.domain.agent import AgentProvider, AgentSlot


class StaticLoader:
    def __init__(self, agents) -> None:
        self.configuration = ConsoleConfiguration(tuple(agents), {})

    def load(self):
        return self.configuration


class LockOnlyStore:
    directory = Path("/config")

    def __init__(self) -> None:
        self.cleared = []

    @contextmanager
    def locked(self):
        yield

    def replace_empty_slot(self, agent):
        raise AssertionError(f"unexpected save: {agent}")

    def clear_slot(self, slot):
        self.cleared.append(slot)


class RecordingSessions:
    def __init__(self, running=()) -> None:
        self.running = set(running)
        self.created = []
        self.focused = []
        self.shown = []

    def exists(self, session):
        return session in self.running

    def create(self, session, directory, provider, slot):
        self.created.append((session, directory, provider, slot))
        self.running.add(session)

    def validate_create(self, session, provider, slot):
        del session, provider, slot

    def focus(self, session):
        self.focused.append(session)

    def show_agent(self, session):
        self.shown.append(session)

    def stop(self, session):
        self.running.remove(session)


class AgentSessionManagerTest(unittest.TestCase):
    def test_lists_empty_running_and_stopped_slots(self) -> None:
        agents = [
            AgentSlot(1, AgentProvider.CODEX, Path("/one"), None, "agent-1"),
            AgentSlot(2),
            AgentSlot(3, AgentProvider.CLAUDE, Path("/three"), None, "agent-3"),
            AgentSlot(4),
            AgentSlot(5),
        ]
        manager = AgentSessionManager(
            StaticLoader(agents), LockOnlyStore(), RecordingSessions({"agent-1"})
        )

        statuses = manager.list()

        self.assertTrue(statuses[0].running)
        self.assertFalse(statuses[1].running)
        self.assertFalse(statuses[2].running)

    def test_starts_configured_absent_session_in_worktree(self) -> None:
        with (
            tempfile.TemporaryDirectory() as project,
            tempfile.TemporaryDirectory() as worktree,
        ):
            agents = [AgentSlot(number) for number in range(1, 6)]
            agents[2] = AgentSlot(
                3,
                AgentProvider.CLAUDE,
                Path(project),
                Path(worktree),
                "agent-3",
            )
            sessions = RecordingSessions()
            manager = AgentSessionManager(
                StaticLoader(agents), LockOnlyStore(), sessions
            )

            manager.start(3)

        self.assertEqual(
            sessions.created,
            [("agent-3", Path(worktree), AgentProvider.CLAUDE, 3)],
        )

    def test_rejects_start_for_empty_or_running_slot(self) -> None:
        agents = [AgentSlot(number) for number in range(1, 6)]
        agents[0] = AgentSlot(1, AgentProvider.CODEX, Path("/tmp"), None, "agent-1")
        sessions = RecordingSessions({"agent-1"})
        manager = AgentSessionManager(StaticLoader(agents), LockOnlyStore(), sessions)

        with self.assertRaisesRegex(ValueError, "already running"):
            manager.start(1)
        with self.assertRaisesRegex(ValueError, "is empty"):
            manager.start(2)

    def test_focuses_session_and_shows_agent_window(self) -> None:
        agents = [AgentSlot(number) for number in range(1, 6)]
        agents[2] = AgentSlot(3, AgentProvider.CLAUDE, Path("/tmp"), None, "agent-3")
        sessions = RecordingSessions({"agent-3"})
        manager = AgentSessionManager(StaticLoader(agents), LockOnlyStore(), sessions)

        manager.focus(3)
        manager.show(3)

        self.assertEqual(sessions.focused, ["agent-3"])
        self.assertEqual(sessions.shown, ["agent-3"])

    def test_focus_starts_absent_session_before_switching(self) -> None:
        with tempfile.TemporaryDirectory() as project:
            agents = [AgentSlot(number) for number in range(1, 6)]
            agents[1] = AgentSlot(
                2,
                AgentProvider.CODEX,
                Path(project),
                None,
                "agent-2",
            )
            sessions = RecordingSessions()
            manager = AgentSessionManager(
                StaticLoader(agents), LockOnlyStore(), sessions
            )

            manager.focus(2)

        self.assertEqual(
            sessions.created,
            [("agent-2", Path(project), AgentProvider.CODEX, 2)],
        )
        self.assertEqual(sessions.focused, ["agent-2"])

    def test_read_only_focus_does_not_lock_or_start(self) -> None:
        agents = [AgentSlot(number) for number in range(1, 6)]
        agents[2] = AgentSlot(3, AgentProvider.CLAUDE, Path("."), None, "agent-3")
        running = RecordingSessions({"agent-3"})
        manager = AgentSessionManager(
            StaticLoader(agents),
            LockOnlyStore(),
            running,
            allow_auto_start=False,
        )

        manager.focus(3)

        self.assertEqual(running.focused, ["agent-3"])
        stopped = AgentSessionManager(
            StaticLoader(agents),
            LockOnlyStore(),
            RecordingSessions(),
            allow_auto_start=False,
        )
        with self.assertRaisesRegex(ValueError, "initialized user configuration"):
            stopped.focus(3)

    def test_start_rejects_relative_launch_directory(self) -> None:
        agents = [AgentSlot(number) for number in range(1, 6)]
        agents[0] = AgentSlot(1, AgentProvider.CODEX, Path("."), None, "agent-1")
        manager = AgentSessionManager(
            StaticLoader(agents), LockOnlyStore(), RecordingSessions()
        )

        with self.assertRaisesRegex(ValueError, "absolute path"):
            manager.start(1)

    def test_stops_running_session_without_clearing_assignment(self) -> None:
        agents = [AgentSlot(number) for number in range(1, 6)]
        agents[0] = AgentSlot(1, AgentProvider.CODEX, Path("/tmp"), None, "agent-1")
        store = LockOnlyStore()
        sessions = RecordingSessions({"agent-1"})
        manager = AgentSessionManager(StaticLoader(agents), store, sessions)

        manager.stop(1)

        self.assertNotIn("agent-1", sessions.running)
        self.assertEqual(store.cleared, [])

    def test_rejects_stopping_absent_session(self) -> None:
        agents = [AgentSlot(number) for number in range(1, 6)]
        agents[0] = AgentSlot(1, AgentProvider.CODEX, Path("/tmp"), None, "agent-1")
        manager = AgentSessionManager(
            StaticLoader(agents), LockOnlyStore(), RecordingSessions()
        )

        with self.assertRaisesRegex(ValueError, "not running"):
            manager.stop(1)

    def test_removes_stopped_assignment_without_deleting_files(self) -> None:
        agents = [AgentSlot(number) for number in range(1, 6)]
        agents[1] = AgentSlot(2, AgentProvider.CLAUDE, Path("/tmp"), None, "agent-2")
        store = LockOnlyStore()
        manager = AgentSessionManager(StaticLoader(agents), store, RecordingSessions())

        manager.remove(2)

        self.assertEqual(store.cleared, [2])

    def test_rejects_removing_running_assignment(self) -> None:
        agents = [AgentSlot(number) for number in range(1, 6)]
        agents[1] = AgentSlot(2, AgentProvider.CLAUDE, Path("/tmp"), None, "agent-2")
        store = LockOnlyStore()
        manager = AgentSessionManager(
            StaticLoader(agents), store, RecordingSessions({"agent-2"})
        )

        with self.assertRaisesRegex(ValueError, "stop it before removing"):
            manager.remove(2)
        self.assertEqual(store.cleared, [])


if __name__ == "__main__":
    unittest.main()
