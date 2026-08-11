import plistlib
import subprocess
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path

from agent_console.adapters.service.launchd import LaunchdServiceAdapter


class RecordingRunner:
    def __init__(
        self,
        return_codes: list[int] | None = None,
        standard_errors: list[str] | None = None,
        standard_outputs: list[str] | None = None,
    ) -> None:
        self.commands: list[list[str]] = []
        self._return_codes = iter(return_codes or [])
        self._standard_errors = iter(standard_errors or [])
        self._standard_outputs = iter(standard_outputs or [])

    def __call__(
        self,
        command: Sequence[str],
        *,
        check: bool,
        capture_output: bool,
        text: bool,
    ) -> subprocess.CompletedProcess[str]:
        del check, capture_output, text
        self.commands.append(list(command))
        return subprocess.CompletedProcess(
            command,
            next(self._return_codes, 0),
            next(self._standard_outputs, ""),
            next(self._standard_errors, ""),
        )


class LaunchdServiceAdapterTest(unittest.TestCase):
    def test_start_kickstarts_a_loaded_inactive_service(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / "agent-console"
            executable.touch()
            runner = RecordingRunner(
                return_codes=[0, 0],
                standard_outputs=["state = exited\n", ""],
            )
            service = LaunchdServiceAdapter(
                executable=executable,
                home=root,
                uid=501,
                runner=runner,
            )
            service.plist_path.parent.mkdir(parents=True, exist_ok=True)
            service.plist_path.touch()

            service.start()

            self.assertEqual(
                runner.commands,
                [
                    ["launchctl", "print", service.service_target],
                    ["launchctl", "kickstart", "-k", service.service_target],
                ],
            )

    def test_install_can_write_service_without_starting_it(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / "agent-console"
            executable.touch()
            configuration = root / "config"
            configuration.mkdir()
            (configuration / "agents.yaml").touch()
            (configuration / "keymap.yaml").touch()
            runner = RecordingRunner(
                return_codes=[113],
                standard_errors=["Could not find service"],
            )
            service = LaunchdServiceAdapter(
                executable=executable,
                home=root,
                uid=501,
                runner=runner,
            )

            service.install(configuration, hook_port=8765, start=False)

            self.assertTrue(service.plist_path.is_file())
            self.assertEqual(
                runner.commands,
                [["launchctl", "print", "gui/501/com.openagentdeck.bridge"]],
            )

    def test_install_writes_service_and_bootstraps_it(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / "bin" / "agent-console"
            executable.parent.mkdir()
            executable.touch()
            configuration = root / "config"
            configuration.mkdir()
            (configuration / "agents.yaml").write_text("agents: {}\n")
            (configuration / "keymap.yaml").write_text("keys: {}\n")
            runner = RecordingRunner(
                return_codes=[113, 0],
                standard_errors=["Could not find service", ""],
            )
            service = LaunchdServiceAdapter(
                executable=executable,
                home=root,
                environment={"PATH": "/opt/homebrew/bin:/usr/bin"},
                uid=501,
                runner=runner,
            )

            service.install(configuration, hook_port=8765)

            with service.plist_path.open("rb") as stream:
                payload = plistlib.load(stream)
            self.assertEqual(
                payload["ProgramArguments"],
                [
                    str(executable.resolve()),
                    "start",
                    "--config-dir",
                    str(configuration.resolve()),
                    "--input",
                    "keyboard",
                    "--session-output",
                    "tmux",
                    "--hook-port",
                    "8765",
                ],
            )
            self.assertEqual(payload["KeepAlive"], {"SuccessfulExit": False})
            self.assertEqual(
                payload["EnvironmentVariables"]["PATH"], "/opt/homebrew/bin:/usr/bin"
            )
            self.assertEqual(
                runner.commands,
                [
                    ["launchctl", "print", "gui/501/com.openagentdeck.bridge"],
                    [
                        "launchctl",
                        "bootstrap",
                        "gui/501",
                        str(service.plist_path),
                    ],
                ],
            )

    def test_install_requires_configuration_and_explicit_force(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / "agent-console"
            executable.touch()
            service = LaunchdServiceAdapter(executable=executable, home=root)

            with self.assertRaisesRegex(ValueError, "initialized configuration"):
                service.install(root / "missing", hook_port=8765)

            configuration = root / "config"
            configuration.mkdir()
            (configuration / "agents.yaml").touch()
            (configuration / "keymap.yaml").touch()
            service.plist_path.parent.mkdir(parents=True)
            service.plist_path.touch()
            with self.assertRaisesRegex(ValueError, "already installed"):
                service.install(configuration, hook_port=8765)

    def test_stop_restart_status_and_uninstall_use_exact_service(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / "agent-console"
            executable.touch()
            runner = RecordingRunner(
                return_codes=[0, 0, 0, 113, 0, 0, 113, 0, 0, 0, 113],
                standard_errors=[
                    "",
                    "",
                    "",
                    "Could not find service",
                    "",
                    "",
                    "Could not find service",
                    "",
                    "",
                    "",
                    "Could not find service",
                ],
                standard_outputs=["state = running\n"],
            )
            service = LaunchdServiceAdapter(
                executable=executable,
                home=root,
                uid=501,
                runner=runner,
            )
            service.plist_path.parent.mkdir(parents=True)
            service.plist_path.touch()

            self.assertTrue(service.is_running())
            service.stop()
            service.restart()
            service.uninstall()

            self.assertFalse(service.plist_path.exists())
            self.assertEqual(
                runner.commands,
                [
                    ["launchctl", "print", "gui/501/com.openagentdeck.bridge"],
                    ["launchctl", "print", "gui/501/com.openagentdeck.bridge"],
                    ["launchctl", "bootout", "gui/501/com.openagentdeck.bridge"],
                    ["launchctl", "print", "gui/501/com.openagentdeck.bridge"],
                    ["launchctl", "print", "gui/501/com.openagentdeck.bridge"],
                    ["launchctl", "bootout", "gui/501/com.openagentdeck.bridge"],
                    ["launchctl", "print", "gui/501/com.openagentdeck.bridge"],
                    [
                        "launchctl",
                        "bootstrap",
                        "gui/501",
                        str(service.plist_path),
                    ],
                    ["launchctl", "print", "gui/501/com.openagentdeck.bridge"],
                    ["launchctl", "bootout", "gui/501/com.openagentdeck.bridge"],
                    ["launchctl", "print", "gui/501/com.openagentdeck.bridge"],
                ],
            )

    def test_restart_waits_until_bootout_finishes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runner = RecordingRunner(
                return_codes=[0, 0, 0, 113, 0],
                standard_errors=["", "", "", "Could not find service", ""],
            )
            delays: list[float] = []
            service = LaunchdServiceAdapter(
                executable=root / "agent-console",
                home=root,
                uid=501,
                runner=runner,
                sleeper=delays.append,
            )
            service.plist_path.parent.mkdir(parents=True)
            service.plist_path.touch()

            service.restart()

            self.assertEqual(delays, [0.1])
            self.assertEqual(runner.commands[-1][1], "bootstrap")

    def test_bootout_failure_never_restarts_or_removes_plist(self) -> None:
        for operation in ("stop", "restart", "uninstall"):
            with (
                self.subTest(operation=operation),
                tempfile.TemporaryDirectory() as directory,
            ):
                root = Path(directory)
                executable = root / "agent-console"
                executable.touch()
                runner = RecordingRunner(
                    return_codes=[0, 5],
                    standard_errors=["", "operation not permitted"],
                )
                service = LaunchdServiceAdapter(
                    executable=executable,
                    home=root,
                    uid=501,
                    runner=runner,
                )
                service.plist_path.parent.mkdir(parents=True)
                service.plist_path.touch()

                with self.assertRaisesRegex(ValueError, "operation not permitted"):
                    getattr(service, operation)()

                self.assertTrue(service.plist_path.exists())
                self.assertNotIn(
                    "bootstrap",
                    [part for command in runner.commands for part in command],
                )

    def test_status_preserves_operational_failure(self) -> None:
        service = LaunchdServiceAdapter(
            executable=Path("/tmp/agent-console"),
            runner=RecordingRunner(
                return_codes=[77],
                standard_errors=["permission denied"],
            ),
        )

        with self.assertRaisesRegex(ValueError, "permission denied"):
            service.is_running()


if __name__ == "__main__":
    unittest.main()
