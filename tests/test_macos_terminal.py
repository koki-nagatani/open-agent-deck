import subprocess
import tempfile
import threading
import unittest
from collections.abc import Sequence
from pathlib import Path

from agent_console.adapters.service.macos_terminal import (
    MacOSTerminalLauncher,
    WezTermLauncher,
    _status_lock,
)


class RecordingRunner:
    def __init__(
        self, *, fail: bool = False, standard_outputs: tuple[str, ...] = ()
    ) -> None:
        self.commands: list[list[str]] = []
        self.launcher_content = ""
        self.fail = fail
        self.standard_outputs = iter(standard_outputs)

    def __call__(
        self,
        command: Sequence[str],
        *,
        check: bool,
        stdout: int | None = None,
        stderr: int,
        text: bool,
    ) -> subprocess.CompletedProcess[str]:
        del check, stdout, stderr, text
        self.commands.append(list(command))
        if str(command[-1]).endswith(".command"):
            self.launcher_content = Path(command[-1]).read_text()
        if self.fail:
            raise subprocess.CalledProcessError(1, command, stderr="open failed")
        return subprocess.CompletedProcess(
            command, 0, next(self.standard_outputs, ""), ""
        )


class RecordingSpawner:
    def __init__(self, error: OSError | None = None) -> None:
        self.commands: list[list[str]] = []
        self.error = error

    def __call__(self, command: Sequence[str], **options: object) -> object:
        self.commands.append(list(command))
        self.options = options
        if self.error is not None:
            raise self.error
        return object()


class MacOSTerminalLauncherTest(unittest.TestCase):
    def test_status_lock_serializes_parallel_open_preparation(self) -> None:
        first_entered = threading.Event()
        release_first = threading.Event()
        second_entered = threading.Event()

        def first() -> None:
            with _status_lock("parallel-test"):
                first_entered.set()
                release_first.wait(2)

        def second() -> None:
            first_entered.wait(2)
            with _status_lock("parallel-test"):
                second_entered.set()

        first_thread = threading.Thread(target=first)
        second_thread = threading.Thread(target=second)
        first_thread.start()
        second_thread.start()
        self.assertTrue(first_entered.wait(1))
        self.assertFalse(second_entered.wait(0.05))
        release_first.set()
        first_thread.join(2)
        second_thread.join(2)
        self.assertTrue(second_entered.is_set())
        lock_path = (
            Path(tempfile.gettempdir()) / "open-agent-deck-status-parallel-test.lock"
        )
        lock_path.unlink()

    def test_opens_terminal_with_self_removing_tmux_launcher(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            runner = RecordingRunner()
            launcher = MacOSTerminalLauncher(
                runner=runner,
                executable_finder=lambda _name: "/opt/homebrew/bin/tmux",
                temporary_parent=Path(directory),
                working_directory=Path(directory),
            )

            launcher.open_tmux("deck")

            self.assertEqual(
                runner.commands,
                [["/usr/bin/open", "-a", "Terminal", runner.commands[0][-1]]],
            )
            self.assertIn('rm -f -- "$0"', runner.launcher_content)
            self.assertIn(
                "exec /opt/homebrew/bin/tmux new-session -A -s deck -c "
                f"{Path(directory).resolve()}",
                runner.launcher_content,
            )
            self.assertEqual(Path(runner.commands[0][-1]).stat().st_mode & 0o777, 0o700)

    def test_rejects_unsafe_session_before_creating_launcher(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            launcher = MacOSTerminalLauncher(temporary_parent=Path(directory))

            with self.assertRaisesRegex(ValueError, "only letters"):
                launcher.open_tmux("deck; touch bad")

            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_open_replaces_managed_status_window_with_one_shot_agent_list(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            runner = RecordingRunner()
            launcher = MacOSTerminalLauncher(
                runner=runner,
                executable_finder=lambda _name: "/opt/homebrew/bin/tmux",
                temporary_parent=Path(directory),
                working_directory=Path(directory),
            )

            launcher.open_tmux(
                "deck",
                status_command=(
                    "/Applications/Agent Deck/agent-console",
                    "agent",
                    "list",
                ),
            )

            self.assertEqual(
                runner.commands[0],
                ["/opt/homebrew/bin/tmux", "has-session", "-t", "=deck"],
            )
            self.assertEqual(runner.commands[1][1], "list-windows")
            self.assertEqual(
                runner.commands[2][1:7],
                ["new-window", "-d", "-t", "=deck", "-n", "status"],
            )
            self.assertEqual(
                runner.commands[2][7:9], ["-c", str(Path(directory).resolve())]
            )
            self.assertIn(
                "'/Applications/Agent Deck/agent-console' agent list; exec",
                runner.commands[2][-1],
            )
            self.assertIn("attach-session -t deck:status", runner.launcher_content)

    def test_open_respawns_existing_status_window_without_replacing_identity(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            runner = RecordingRunner(standard_outputs=("", "status\n"))
            launcher = MacOSTerminalLauncher(
                runner=runner,
                executable_finder=lambda _name: "/opt/homebrew/bin/tmux",
                temporary_parent=Path(directory),
                working_directory=Path(directory),
            )

            launcher.open_tmux(
                "deck", status_command=("/agent-console", "agent", "list")
            )

            respawn = next(
                command for command in runner.commands if "respawn-window" in command
            )
            self.assertEqual(
                respawn[1:5], ["respawn-window", "-k", "-t", "=deck:status"]
            )
            self.assertEqual(respawn[5:7], ["-c", str(Path(directory).resolve())])
            self.assertFalse(
                any("kill-window" in command for command in runner.commands)
            )

    def test_status_session_operational_failure_is_preserved(self) -> None:
        def runner(command, **_options):
            return subprocess.CompletedProcess(command, 2, "", "server unavailable")

        launcher = MacOSTerminalLauncher(
            runner=runner,
            executable_finder=lambda _name: "/opt/homebrew/bin/tmux",
        )

        with self.assertRaisesRegex(ValueError, "server unavailable"):
            launcher.open_tmux(
                "deck", status_command=("/agent-console", "agent", "list")
            )

    def test_removes_launcher_when_open_fails(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            runner = RecordingRunner(fail=True)
            launcher = MacOSTerminalLauncher(
                runner=runner,
                executable_finder=lambda _name: "/usr/bin/tmux",
                temporary_parent=Path(directory),
            )

            with self.assertRaisesRegex(ValueError, "open failed"):
                launcher.open_tmux("deck")

            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_rejects_missing_tmux(self) -> None:
        launcher = MacOSTerminalLauncher(executable_finder=lambda _name: None)

        with self.assertRaisesRegex(ValueError, "tmux executable"):
            launcher.open_tmux("deck")

    def test_wezterm_starts_tmux_with_exact_arguments(self) -> None:
        spawner = RecordingSpawner()
        paths = {
            "wezterm": "/Applications/WezTerm.app/Contents/MacOS/wezterm",
            "tmux": "/opt/homebrew/bin/tmux",
        }
        launcher = WezTermLauncher(
            spawner=spawner,  # type: ignore[arg-type]
            executable_finder=paths.get,
            working_directory=Path("/tmp"),
        )

        launcher.open_tmux("deck")

        self.assertEqual(
            spawner.commands,
            [
                [
                    paths["wezterm"],
                    "start",
                    "--",
                    paths["tmux"],
                    "new-session",
                    "-A",
                    "-s",
                    "deck",
                    "-c",
                    str(Path("/tmp").resolve()),
                ]
            ],
        )
        self.assertTrue(spawner.options["start_new_session"])

    def test_wezterm_can_attach_to_an_exact_agent_window(self) -> None:
        spawner = RecordingSpawner()
        runner = RecordingRunner(standard_outputs=("42\n", ""))
        launcher = WezTermLauncher(
            spawner=spawner,  # type: ignore[arg-type]
            runner=runner,
            executable_finder=lambda name: f"/bin/{name}",
            application_activator=lambda _bundle_identifier: True,
        )

        launcher.open_tmux("agent-1", attach_target="agent-1:^")

        self.assertEqual(spawner.commands, [])
        self.assertEqual(
            runner.commands[0],
            [
                "/bin/wezterm",
                "cli",
                "spawn",
                "--new-window",
                "--cwd",
                str(Path.home()),
                "--",
                "/bin/tmux",
                "attach-session",
                "-t",
                "agent-1:^",
            ],
        )
        self.assertEqual(
            runner.commands[1],
            [
                "/bin/wezterm",
                "cli",
                "activate-pane",
                "--pane-id",
                "42",
            ],
        )

    def test_wezterm_translates_spawn_failure(self) -> None:
        launcher = WezTermLauncher(
            spawner=RecordingSpawner(PermissionError("denied")),  # type: ignore[arg-type]
            executable_finder=lambda name: f"/bin/{name}",
        )

        with self.assertRaisesRegex(ValueError, "denied"):
            launcher.open_tmux("deck")
