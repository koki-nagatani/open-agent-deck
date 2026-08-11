import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from agent_console.adapters.configuration.config_store import (
    packaged_configuration_directory,
)
from agent_console.adapters.configuration.yaml_loader import YamlConfigurationLoader
from agent_console.adapters.device.raw_hid_protocol import Capability, DeviceInfo
from agent_console.adapters.device.raw_hid_transport import DeviceIdentity
from agent_console.adapters.service.macos_setup import RawHidDeviceCandidate
from agent_console.application.diagnostics import DiagnosticCheck, DiagnosticStatus
from agent_console.application.ports.configuration import (
    ConsoleConfiguration,
    ControlConfiguration,
    ControlLedConfiguration,
    RawHidConfiguration,
)
from agent_console.domain.agent import AgentProvider, AgentSlot, AgentState
from agent_console.main import (
    _ensure_provider_hook,
    active_executable_path,
    build_parser,
    main,
    run_agent_create,
    run_bridge,
    run_claude_hook,
    run_codex_hook,
    run_device_info,
    run_device_snapshot,
    run_open_terminal,
    run_service_command,
    run_setup,
    run_tmux_attach,
)


class RecordingSessionOutput:
    def __init__(self) -> None:
        self.focused: list[str] = []

    def focus(self, tmux_session: str) -> None:
        self.focused.append(tmux_session)

    def show_agent(self, tmux_session: str) -> None:
        del tmux_session


class TmuxCommandTest(unittest.TestCase):
    def test_parses_tmux_attach_command(self) -> None:
        arguments = build_parser().parse_args(["tmux", "attach", "agent-3"])

        self.assertEqual(arguments.command, "tmux")
        self.assertEqual(arguments.tmux_command, "attach")
        self.assertEqual(arguments.session, "agent-3")

    def test_dispatches_session_to_output_adapter(self) -> None:
        output = RecordingSessionOutput()

        run_tmux_attach("agent-3", output)

        self.assertEqual(output.focused, ["agent-3"])


class RecordingTerminalLauncher:
    def __init__(self) -> None:
        self.sessions: list[str] = []

    def open_tmux(
        self, session: str, *, attach_target=None, status_command=None
    ) -> None:
        del attach_target
        self.sessions.append(session)
        self.status_command = status_command


class RecordingBridgeControl:
    def __init__(self) -> None:
        self.cleared = 0

    def clear_selection(self) -> bool:
        self.cleared += 1
        return True


class OpenCommandTest(unittest.TestCase):
    def test_parses_default_display_session(self) -> None:
        arguments = build_parser().parse_args(["open"])

        self.assertEqual(arguments.command, "open")
        self.assertEqual(arguments.session, "deck")

    def test_dispatches_custom_display_session(self) -> None:
        launcher = RecordingTerminalLauncher()
        control = RecordingBridgeControl()

        run_open_terminal(
            "my-deck",
            launcher=launcher,
            control=control,  # type: ignore[arg-type]
            executable=Path("/agent-console"),
            config_directory=packaged_configuration_directory(),
        )

        self.assertEqual(launcher.sessions, ["my-deck"])
        self.assertEqual(
            launcher.status_command,
            (
                "/agent-console",
                "agent",
                "list",
                "--config-dir",
                str(packaged_configuration_directory()),
            ),
        )
        self.assertEqual(control.cleared, 1)


class CodexCommandTest(unittest.TestCase):
    def test_parses_codex_hook_relay(self) -> None:
        arguments = build_parser().parse_args(
            ["codex", "hook", "--slot", "1", "--port", "8765"]
        )

        self.assertEqual(arguments.command, "codex")
        self.assertEqual(arguments.codex_command, "hook")
        self.assertEqual(arguments.slot, 1)
        self.assertEqual(arguments.port, 8765)

    def test_parses_dynamic_slot_hook_relay(self) -> None:
        arguments = build_parser().parse_args(["codex", "hook", "--port", "8765"])

        self.assertIsNone(arguments.slot)

    def test_hook_uses_deck_slot_environment(self) -> None:
        with patch("agent_console.main.CodexHookRelay") as relay:
            run_codex_hook(
                None,
                8765,
                input_stream=StringIO('{"hook_event_name":"Stop"}'),
                environment={"AGENT_DECK_SLOT": "2"},
            )

        relay.assert_called_once_with(slot=2, port=8765, timeout=2)
        relay.return_value.send.assert_called_once_with({"hook_event_name": "Stop"})

    def test_receiver_failure_is_advisory(self) -> None:
        error = StringIO()
        with patch(
            "agent_console.main.CodexHookRelay.send",
            side_effect=ValueError("receiver unavailable"),
        ):
            run_codex_hook(
                1,
                8765,
                input_stream=StringIO('{"hook_event_name":"Stop"}'),
                error_stream=error,
            )

        self.assertIn("warning: receiver unavailable", error.getvalue())

    def test_never_writes_structured_permission_decision_to_stdout(self) -> None:
        output = StringIO()
        decision = {
            "hookSpecificOutput": {
                "hookEventName": "PermissionRequest",
                "decision": {"behavior": "allow"},
            }
        }
        with patch("agent_console.main.CodexHookRelay.send", return_value=decision):
            run_codex_hook(
                1,
                8765,
                input_stream=StringIO('{"hook_event_name":"PermissionRequest"}'),
                output_stream=output,
            )

        self.assertEqual(output.getvalue(), "")


class ClaudeCommandTest(unittest.TestCase):
    def test_parses_dynamic_slot_hook_relay(self) -> None:
        arguments = build_parser().parse_args(["claude", "hook", "--port", "8765"])

        self.assertEqual(arguments.command, "claude")
        self.assertEqual(arguments.claude_command, "hook")
        self.assertIsNone(arguments.slot)

    def test_hook_uses_deck_slot_environment(self) -> None:
        with patch("agent_console.main.ClaudeHookRelay") as relay:
            run_claude_hook(
                None,
                8765,
                input_stream=StringIO('{"hook_event_name":"Stop"}'),
                environment={"AGENT_DECK_SLOT": "3"},
            )

        relay.assert_called_once_with(slot=3, port=8765, timeout=2)
        relay.return_value.send.assert_called_once_with({"hook_event_name": "Stop"})


class RecordingService:
    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []
        self.stdout_path = Path("/logs/bridge.log")
        self.stderr_path = Path("/logs/bridge.error.log")

    def start(self) -> None:
        self.calls.append(("start",))

    def install(
        self,
        configuration_directory: Path,
        *,
        hook_port: int,
        force: bool = False,
        start: bool = True,
    ) -> None:
        self.calls.append(("install", configuration_directory, hook_port, force, start))

    def stop(self) -> None:
        self.calls.append(("stop",))

    def restart(self) -> None:
        self.calls.append(("restart",))

    def is_running(self) -> bool:
        self.calls.append(("status",))
        return True

    def uninstall(self) -> None:
        self.calls.append(("uninstall",))


class RecordingSetupAssistant:
    def __init__(self, *, accessibility: bool = True) -> None:
        self.accessibility = accessibility
        self.opened_settings = 0

    @staticmethod
    def discover_raw_hid_devices() -> tuple[RawHidDeviceCandidate, ...]:
        return (
            RawHidDeviceCandidate(
                "Handyman Open Agent Deck",
                0x8884,
                0x0908,
                0xFF60,
                0x0061,
                None,
                None,
            ),
        )

    @staticmethod
    def verify_device(candidate: RawHidDeviceCandidate) -> None:
        del candidate

    def accessibility_granted(self) -> bool:
        return self.accessibility

    def open_accessibility_settings(self) -> None:
        self.opened_settings += 1
        self.accessibility = True


class ServiceCommandTest(unittest.TestCase):
    def test_resolves_path_invocation_to_the_installed_executable(self) -> None:
        with patch(
            "agent_console.main.shutil.which", return_value="/tools/agent-console"
        ):
            executable = active_executable_path("agent-console")

        self.assertEqual(executable, Path("/tools/agent-console"))

    def test_rejects_unresolved_bare_executable_name(self) -> None:
        with (
            patch("agent_console.main.shutil.which", return_value=None),
            self.assertRaisesRegex(ValueError, "was not found on PATH"),
        ):
            active_executable_path("agent-console")

    def test_parses_service_install(self) -> None:
        arguments = build_parser().parse_args(
            ["service", "install", "--hook-port", "9876", "--force"]
        )

        self.assertEqual(arguments.service_command, "install")
        self.assertEqual(arguments.hook_port, 9876)
        self.assertTrue(arguments.force)

    def test_dispatches_service_lifecycle_and_logs(self) -> None:
        service = RecordingService()
        output = StringIO()

        for command in ("start", "stop", "restart", "status", "logs", "uninstall"):
            run_service_command(
                command,
                service=service,  # type: ignore[arg-type]
                output_stream=output,
            )

        self.assertEqual(
            service.calls,
            [("start",), ("stop",), ("restart",), ("status",), ("uninstall",)],
        )
        self.assertIn("service: running", output.getvalue())
        self.assertIn("/logs/bridge.log", output.getvalue())


class SetupCommandTest(unittest.TestCase):
    def test_parses_noninteractive_setup(self) -> None:
        arguments = build_parser().parse_args(
            [
                "setup",
                "--terminal",
                "wezterm",
                "--raw-hid",
                "enabled",
                "--default-provider",
                "claude",
                "--hook-port",
                "9876",
            ]
        )

        self.assertEqual(arguments.command, "setup")
        self.assertEqual(arguments.terminal, "wezterm")
        self.assertEqual(arguments.raw_hid, "enabled")
        self.assertEqual(arguments.default_provider, "claude")
        self.assertEqual(arguments.hook_port, 9876)

    def test_initializes_configuration_saves_terminal_and_installs_service(
        self,
    ) -> None:
        class PassingDoctor:
            @staticmethod
            def run(configuration_directory: Path, executable: Path):
                self.assertTrue((configuration_directory / "agents.yaml").is_file())
                self.assertEqual(executable, Path("/agent-console"))
                return (
                    DiagnosticCheck(
                        "codex", DiagnosticStatus.PASS, "codex-cli available"
                    ),
                )

        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "config"
            service = RecordingService()
            output = StringIO()

            status = run_setup(
                config_directory=destination,
                terminal="wezterm",
                default_provider="claude",
                raw_hid="enabled",
                hook_port=9876,
                service=service,  # type: ignore[arg-type]
                doctor=PassingDoctor(),  # type: ignore[arg-type]
                executable=Path("/agent-console"),
                output_stream=output,
            )
            configuration = YamlConfigurationLoader(destination).load()

        self.assertEqual(status, 0)
        self.assertEqual(configuration.terminal.application, "wezterm")
        self.assertEqual(configuration.default_provider, AgentProvider.CLAUDE)
        self.assertTrue(all(slot.provider is None for slot in configuration.agents))
        self.assertEqual(
            service.calls,
            [("install", destination, 9876, True, False)],
        )
        self.assertIn("Setup diagnostics:", output.getvalue())

    def test_noninteractive_setup_holds_service_when_accessibility_is_missing(
        self,
    ) -> None:
        class PassingDoctor:
            @staticmethod
            def run(configuration_directory: Path, executable: Path):
                del configuration_directory, executable
                return (
                    DiagnosticCheck(
                        "service",
                        DiagnosticStatus.FAIL,
                        "installed but intentionally stopped",
                    ),
                )

        with tempfile.TemporaryDirectory() as directory:
            service = RecordingService()
            output = StringIO()
            status = run_setup(
                config_directory=Path(directory),
                terminal="terminal",
                raw_hid="enabled",
                output_stream=output,
                service=service,  # type: ignore[arg-type]
                doctor=PassingDoctor(),  # type: ignore[arg-type]
                executable=Path("/agent-console"),
                setup_assistant=RecordingSetupAssistant(  # type: ignore[arg-type]
                    accessibility=False
                ),
                sleeper=lambda _seconds: None,
            )

            self.assertEqual(status, 0)
        self.assertEqual(service.calls[0][-1], False)
        self.assertEqual(len(service.calls), 1)
        self.assertIn("Non-interactive setup left", output.getvalue())
        self.assertIn("background service stopped", output.getvalue())

    def test_interactive_setup_defaults_to_terminal(self) -> None:
        class PassingDoctor:
            @staticmethod
            def run(configuration_directory: Path, executable: Path):
                del configuration_directory, executable
                return ()

        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "config"
            status = run_setup(
                config_directory=destination,
                input_stream=StringIO("\n\n\n\n"),
                output_stream=StringIO(),
                service=RecordingService(),  # type: ignore[arg-type]
                doctor=PassingDoctor(),  # type: ignore[arg-type]
                executable=Path("/agent-console"),
                setup_assistant=RecordingSetupAssistant(),  # type: ignore[arg-type]
            )
            application = (
                YamlConfigurationLoader(destination).load().terminal.application
            )
            raw_hid_enabled = (
                YamlConfigurationLoader(destination).load().raw_hid.enabled
            )
            default_provider = (
                YamlConfigurationLoader(destination).load().default_provider
            )

        self.assertEqual(status, 0)
        self.assertEqual(application, "terminal")
        self.assertTrue(raw_hid_enabled)
        self.assertEqual(default_provider, AgentProvider.CODEX)

    def test_interactive_setup_records_selected_default_provider(self) -> None:
        class PassingDoctor:
            @staticmethod
            def run(configuration_directory: Path, executable: Path):
                del configuration_directory, executable
                return ()

        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "config"
            status = run_setup(
                config_directory=destination,
                input_stream=StringIO("\n2\n0\n\n"),
                output_stream=StringIO(),
                service=RecordingService(),  # type: ignore[arg-type]
                doctor=PassingDoctor(),  # type: ignore[arg-type]
                executable=Path("/agent-console"),
                setup_assistant=RecordingSetupAssistant(),  # type: ignore[arg-type]
            )
            configuration = YamlConfigurationLoader(destination).load()

        self.assertEqual(status, 0)
        self.assertEqual(configuration.default_provider, AgentProvider.CLAUDE)

    def test_interactive_prompt_is_flushed_before_reading(self) -> None:
        class FlushingOutput(StringIO):
            flushed = False

            def flush(self) -> None:
                self.flushed = True
                super().flush()

        class AssertingInput:
            @staticmethod
            def readline() -> str:
                testcase.assertTrue(output.flushed)
                return "\n"

        class PassingDoctor:
            @staticmethod
            def run(configuration_directory: Path, executable: Path):
                del configuration_directory, executable
                return ()

        with tempfile.TemporaryDirectory() as directory:
            testcase = self
            output = FlushingOutput()
            run_setup(
                config_directory=Path(directory),
                input_stream=AssertingInput(),  # type: ignore[arg-type]
                output_stream=output,
                service=RecordingService(),  # type: ignore[arg-type]
                doctor=PassingDoctor(),  # type: ignore[arg-type]
                executable=Path("/agent-console"),
                setup_assistant=RecordingSetupAssistant(),  # type: ignore[arg-type]
            )

    def test_setup_guides_accessibility_and_prints_next_steps(self) -> None:
        class PassingDoctor:
            @staticmethod
            def run(configuration_directory: Path, executable: Path):
                del configuration_directory, executable
                return (
                    DiagnosticCheck(
                        "service",
                        DiagnosticStatus.FAIL,
                        "installed but intentionally stopped",
                    ),
                )

        with tempfile.TemporaryDirectory() as directory:
            assistant = RecordingSetupAssistant(accessibility=False)
            service = RecordingService()
            output = StringIO()
            status = run_setup(
                config_directory=Path(directory),
                input_stream=StringIO("\n\n\n\n\n\n"),
                output_stream=output,
                service=service,  # type: ignore[arg-type]
                doctor=PassingDoctor(),  # type: ignore[arg-type]
                executable=Path("/agent-console"),
                setup_assistant=assistant,  # type: ignore[arg-type]
                sleeper=lambda _seconds: None,
            )

        self.assertEqual(status, 0)
        self.assertEqual(assistant.opened_settings, 1)
        self.assertEqual(service.calls[0][-1], False)
        self.assertNotIn(("start",), service.calls)
        self.assertIn("agent-console service start", output.getvalue())
        self.assertIn("Press Command+Shift+G", output.getvalue())
        self.assertIn("Paste this path", output.getvalue())
        self.assertIn("/agent-console", output.getvalue())
        self.assertNotIn("installed but intentionally stopped", output.getvalue())

    def test_setup_guides_failed_doctor_checks_and_reruns_them(self) -> None:
        class RepairableDoctor:
            calls = 0

            @classmethod
            def run(cls, configuration_directory: Path, executable: Path):
                del configuration_directory, executable
                cls.calls += 1
                if cls.calls == 1:
                    return (
                        DiagnosticCheck(
                            "tmux",
                            DiagnosticStatus.FAIL,
                            "keyboard access is not granted",
                            "install tmux",
                        ),
                    )
                return (
                    DiagnosticCheck(
                        "tmux",
                        DiagnosticStatus.PASS,
                        "tmux available",
                    ),
                )

        with tempfile.TemporaryDirectory() as directory:
            output = StringIO()
            status = run_setup(
                config_directory=Path(directory),
                input_stream=StringIO("\n\n\n\n\n"),
                output_stream=output,
                service=RecordingService(),  # type: ignore[arg-type]
                doctor=RepairableDoctor(),  # type: ignore[arg-type]
                executable=Path("/agent-console"),
                setup_assistant=RecordingSetupAssistant(),  # type: ignore[arg-type]
            )

        self.assertEqual(status, 0)
        self.assertEqual(RepairableDoctor.calls, 2)
        self.assertIn("Setup needs attention", output.getvalue())
        self.assertIn("Rechecking setup diagnostics", output.getvalue())
        self.assertIn("Setup complete.", output.getvalue())

    def test_accessibility_prompt_eof_continues_to_diagnostics(self) -> None:
        class PassingDoctor:
            @staticmethod
            def run(configuration_directory: Path, executable: Path):
                del configuration_directory, executable
                return ()

        with tempfile.TemporaryDirectory() as directory:
            service = RecordingService()
            output = StringIO()

            status = run_setup(
                config_directory=Path(directory),
                input_stream=StringIO("\n\n\n\n"),
                output_stream=output,
                service=service,  # type: ignore[arg-type]
                doctor=PassingDoctor(),  # type: ignore[arg-type]
                executable=Path("/agent-console"),
                setup_assistant=RecordingSetupAssistant(  # type: ignore[arg-type]
                    accessibility=False
                ),
                sleeper=lambda _seconds: None,
            )

        self.assertEqual(status, 0)
        self.assertEqual(service.calls[0][0], "install")
        self.assertEqual(service.calls[0][-1], False)
        self.assertEqual(len(service.calls), 1)
        self.assertIn("setup skipped", output.getvalue())
        self.assertIn("left stopped until the explicit start step", output.getvalue())
        self.assertIn("Next steps:", output.getvalue())

    def test_rejects_negative_device_selection_before_mutation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "config"
            with self.assertRaisesRegex(ValueError, "out of range"):
                run_setup(
                    config_directory=destination,
                    input_stream=StringIO("\n\n-1\n"),
                    output_stream=StringIO(),
                    service=RecordingService(),  # type: ignore[arg-type]
                    executable=Path("/agent-console"),
                    setup_assistant=RecordingSetupAssistant(),  # type: ignore[arg-type]
                )
            self.assertFalse(destination.exists())

    def test_rejects_devices_without_unique_persisted_identity(self) -> None:
        class DuplicateAssistant(RecordingSetupAssistant):
            @staticmethod
            def discover_raw_hid_devices() -> tuple[RawHidDeviceCandidate, ...]:
                candidate = RecordingSetupAssistant.discover_raw_hid_devices()[0]
                return candidate, candidate

        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "config"
            with self.assertRaisesRegex(ValueError, "unique firmware serial"):
                run_setup(
                    config_directory=destination,
                    input_stream=StringIO("\n\n"),
                    output_stream=StringIO(),
                    service=RecordingService(),  # type: ignore[arg-type]
                    executable=Path("/agent-console"),
                    setup_assistant=DuplicateAssistant(),  # type: ignore[arg-type]
                )
            self.assertFalse(destination.exists())

    def test_noninteractive_setup_requires_explicit_terminal(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "config"
            with self.assertRaisesRegex(ValueError, "--terminal"):
                run_setup(
                    config_directory=destination,
                    input_stream=StringIO(""),
                    output_stream=StringIO(),
                    service=RecordingService(),  # type: ignore[arg-type]
                )
            self.assertFalse(destination.exists())

    def test_setup_rejects_invalid_default_provider_before_mutation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "config"
            service = RecordingService()
            with self.assertRaisesRegex(ValueError, "codex or claude"):
                run_setup(
                    config_directory=destination,
                    terminal="terminal",
                    default_provider="other",
                    raw_hid="disabled",
                    output_stream=StringIO(),
                    service=service,  # type: ignore[arg-type]
                )
            self.assertFalse(destination.exists())
            self.assertEqual(service.calls, [])

    def test_setup_rejects_symlinked_configuration_before_service_change(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            destination = root / "config"
            destination.mkdir()
            target = root / "managed-agents.yaml"
            target.write_text("agents: {}\n", encoding="utf-8")
            (destination / "agents.yaml").symlink_to(target)
            service = RecordingService()

            with self.assertRaisesRegex(ValueError, "symlinked"):
                run_setup(
                    config_directory=destination,
                    terminal="terminal",
                    raw_hid="enabled",
                    output_stream=StringIO(),
                    service=service,  # type: ignore[arg-type]
                )

            self.assertEqual(service.calls, [])
            self.assertTrue((destination / "agents.yaml").is_symlink())
            self.assertEqual(target.read_text(encoding="utf-8"), "agents: {}\n")

    def test_setup_rejects_symlinked_machine_preferences(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            destination = root / "config"
            destination.mkdir()
            target = root / "managed-setup.yaml"
            target.write_text("terminal:\n  application: terminal\n", encoding="utf-8")
            (destination / "setup.yaml").symlink_to(target)
            service = RecordingService()

            with self.assertRaisesRegex(ValueError, "setup.yaml"):
                run_setup(
                    config_directory=destination,
                    terminal="terminal",
                    raw_hid="enabled",
                    output_stream=StringIO(),
                    service=service,  # type: ignore[arg-type]
                )

            self.assertEqual(service.calls, [])
            self.assertTrue((destination / "setup.yaml").is_symlink())

    def test_setup_rejects_unresolved_executable_before_mutation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "config"
            service = RecordingService()
            with (
                patch("agent_console.main.sys.argv", ["agent-console"]),
                patch("agent_console.main.shutil.which", return_value=None),
                self.assertRaisesRegex(ValueError, "was not found on PATH"),
            ):
                run_setup(
                    config_directory=destination,
                    terminal="terminal",
                    raw_hid="enabled",
                    output_stream=StringIO(),
                    service=service,  # type: ignore[arg-type]
                )

            self.assertFalse(destination.exists())
            self.assertEqual(service.calls, [])

    def test_setup_fills_only_missing_configuration_file(self) -> None:
        class PassingDoctor:
            @staticmethod
            def run(configuration_directory: Path, executable: Path):
                del configuration_directory, executable
                return ()

        defaults = packaged_configuration_directory()
        for existing_name, missing_name in (
            ("agents.yaml", "keymap.yaml"),
            ("keymap.yaml", "agents.yaml"),
        ):
            with (
                self.subTest(existing=existing_name),
                tempfile.TemporaryDirectory() as directory,
            ):
                destination = Path(directory) / "config"
                destination.mkdir()
                original = (defaults / existing_name).read_bytes() + b"\n# preserved\n"
                (destination / existing_name).write_bytes(original)

                run_setup(
                    config_directory=destination,
                    terminal="terminal",
                    raw_hid="enabled",
                    output_stream=StringIO(),
                    service=RecordingService(),  # type: ignore[arg-type]
                    doctor=PassingDoctor(),  # type: ignore[arg-type]
                    executable=Path("/agent-console"),
                )

                self.assertTrue((destination / missing_name).is_file())
                self.assertEqual((destination / existing_name).read_bytes(), original)

    def test_service_failure_preserves_existing_terminal_configuration(self) -> None:
        class FailingService(RecordingService):
            def install(
                self,
                configuration_directory: Path,
                *,
                hook_port: int,
                force: bool = False,
                start: bool = True,
            ) -> None:
                del configuration_directory, hook_port, force, start
                raise ValueError("launchd failed")

        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory)
            defaults = packaged_configuration_directory()
            for name in ("agents.yaml", "keymap.yaml"):
                (destination / name).write_bytes((defaults / name).read_bytes())
            path = destination / "agents.yaml"
            original = path.read_bytes()

            with self.assertRaisesRegex(ValueError, "launchd failed"):
                run_setup(
                    config_directory=destination,
                    terminal="wezterm",
                    raw_hid="enabled",
                    output_stream=StringIO(),
                    service=FailingService(),  # type: ignore[arg-type]
                    executable=Path("/agent-console"),
                )

            self.assertEqual(path.read_bytes(), original)
            self.assertFalse((destination / "setup.yaml").exists())


class AgentCommandTest(unittest.TestCase):
    def test_create_uses_custom_port_for_hook_install_and_reload(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            configuration = Path(directory)
            with (
                patch("agent_console.main.AgentProvisioner") as provisioner_type,
                patch("agent_console.main.JsonProviderHookSetup") as setup_type,
                patch("agent_console.main.BridgeControlClient") as control_type,
            ):
                provisioner_type.return_value.create.return_value = AgentSlot(
                    5,
                    AgentProvider.CODEX,
                    project_path=Path("/tmp"),
                    tmux_session="agent-5",
                )
                setup_type.return_value.is_configured.return_value = False
                setup_type.return_value.install.return_value = Path("/hooks.json")
                control_type.return_value.reload_configuration.return_value = True

                run_agent_create(
                    5,
                    AgentProvider.CODEX,
                    Path("/tmp"),
                    config_directory=configuration,
                    hook_setup_mode="install",
                    hook_port=9876,
                    output_stream=StringIO(),
                )

        setup_type.assert_called_once_with(port=9876)
        setup_type.return_value.install.assert_called_once_with(AgentProvider.CODEX)
        control_type.assert_called_once_with(9876)
        control_type.return_value.reload_configuration.assert_called_once_with(
            configuration
        )

    def test_hook_prompt_eof_requires_explicit_mode(self) -> None:
        class Setup:
            @staticmethod
            def is_configured(provider: AgentProvider) -> bool:
                del provider
                return False

            @staticmethod
            def install(provider: AgentProvider) -> Path:
                raise AssertionError(f"unexpected install: {provider}")

        with self.assertRaisesRegex(ValueError, "--hook-setup install"):
            _ensure_provider_hook(
                AgentProvider.CODEX,
                Setup(),
                mode="ask",
                input_stream=StringIO(""),
                output_stream=StringIO(),
            )

    def test_occupied_create_does_not_inspect_or_install_hooks(self) -> None:
        class Setup:
            @staticmethod
            def is_configured(provider: AgentProvider) -> bool:
                raise AssertionError(f"unexpected hook inspection: {provider}")

            @staticmethod
            def install(provider: AgentProvider) -> Path:
                raise AssertionError(f"unexpected install: {provider}")

        with tempfile.TemporaryDirectory() as directory:
            configuration = Path(directory)
            defaults = packaged_configuration_directory()
            for name in ("agents.yaml", "keymap.yaml"):
                (configuration / name).write_text(
                    (defaults / name).read_text(encoding="utf-8"),
                    encoding="utf-8",
                )

            with self.assertRaisesRegex(ValueError, "already occupied"):
                run_agent_create(
                    1,
                    AgentProvider.CODEX,
                    Path("/tmp"),
                    config_directory=configuration,
                    hook_setup=Setup(),
                )

    def test_missing_provider_hook_is_installed_after_confirmation(self) -> None:
        class Setup:
            installed: list[AgentProvider] = []

            @staticmethod
            def is_configured(provider: AgentProvider) -> bool:
                del provider
                return False

            def install(self, provider: AgentProvider) -> Path:
                self.installed.append(provider)
                return Path("/hooks.json")

        setup = Setup()
        output = StringIO()

        _ensure_provider_hook(
            AgentProvider.CODEX,
            setup,
            mode="ask",
            input_stream=StringIO("yes\n"),
            output_stream=output,
        )

        self.assertEqual(setup.installed, [AgentProvider.CODEX])
        self.assertIn("Install it?", output.getvalue())

    def test_configured_provider_hook_does_not_prompt_or_write(self) -> None:
        class Setup:
            @staticmethod
            def is_configured(provider: AgentProvider) -> bool:
                del provider
                return True

            @staticmethod
            def install(provider: AgentProvider) -> Path:
                raise AssertionError(f"unexpected install: {provider}")

        output = StringIO()
        _ensure_provider_hook(
            AgentProvider.CLAUDE,
            Setup(),
            mode="ask",
            input_stream=StringIO(""),
            output_stream=output,
        )

        self.assertEqual(output.getvalue(), "")

    def test_parses_agent_create(self) -> None:
        arguments = build_parser().parse_args(
            [
                "agent",
                "create",
                "2",
                "--provider",
                "claude",
                "--project",
                "/projects/example",
                "--worktree",
                "/worktrees/example",
                "--session",
                "feature-agent",
            ]
        )

        self.assertEqual(arguments.command, "agent")
        self.assertEqual(arguments.agent_command, "create")
        self.assertEqual(arguments.slot, 2)
        self.assertEqual(arguments.provider, "claude")
        self.assertEqual(arguments.project, Path("/projects/example"))
        self.assertEqual(arguments.worktree, Path("/worktrees/example"))
        self.assertEqual(arguments.session, "feature-agent")

    def test_parses_new_worktree_agent_create(self) -> None:
        arguments = build_parser().parse_args(
            [
                "agent",
                "create",
                "2",
                "--provider",
                "codex",
                "--project",
                "/projects/example",
                "--new-worktree",
                "/worktrees/feature",
                "--branch",
                "agent/feature",
            ]
        )

        self.assertEqual(arguments.new_worktree, Path("/worktrees/feature"))
        self.assertEqual(arguments.branch, "agent/feature")

    def test_create_uses_setup_provider_and_current_directory_by_default(self) -> None:
        arguments = build_parser().parse_args(["agent", "create", "2"])
        self.assertIsNone(arguments.provider)
        self.assertIsNone(arguments.project)

        with tempfile.TemporaryDirectory() as directory:
            configuration = Path(directory)
            current_project = configuration / "project"
            current_project.mkdir()
            defaults = packaged_configuration_directory()
            for name in ("agents.yaml", "keymap.yaml"):
                (configuration / name).write_bytes((defaults / name).read_bytes())
            (configuration / "setup.yaml").write_text(
                "agent:\n  default_provider: claude\n",
                encoding="utf-8",
            )
            with (
                patch("agent_console.main.AgentProvisioner") as provisioner_type,
                patch.object(Path, "cwd", return_value=current_project),
            ):
                provisioner_type.return_value.create.return_value = AgentSlot(
                    2,
                    AgentProvider.CLAUDE,
                    project_path=current_project,
                    tmux_session="agent-2",
                )
                run_agent_create(
                    2,
                    config_directory=configuration,
                    hook_setup_mode="skip",
                    output_stream=StringIO(),
                )

        provisioner_type.return_value.validate.assert_called_once_with(
            2,
            AgentProvider.CLAUDE,
            current_project,
            worktree_path=None,
            new_worktree_path=None,
            branch=None,
            tmux_session=None,
        )
        provisioner_type.return_value.create.assert_called_once_with(
            2,
            AgentProvider.CLAUDE,
            current_project,
            worktree_path=None,
            new_worktree_path=None,
            branch=None,
            tmux_session=None,
        )

    def test_parses_agent_lifecycle_commands(self) -> None:
        for command in ("start", "focus", "show", "stop", "remove"):
            with self.subTest(command=command):
                arguments = build_parser().parse_args(["agent", command, "3"])
                self.assertEqual(arguments.agent_command, command)
                self.assertEqual(arguments.slot, 3)

        listed = build_parser().parse_args(["agent", "list"])
        self.assertEqual(listed.agent_command, "list")
        self.assertFalse(hasattr(listed, "slot"))

    def test_rejects_explicit_packaged_configuration_for_create(self) -> None:
        with self.assertRaisesRegex(ValueError, "initialize user configuration"):
            run_agent_create(
                2,
                AgentProvider.CLAUDE,
                Path("/tmp"),
                config_directory=packaged_configuration_directory(),
            )


class RecordingRawHidTransport:
    def __init__(self) -> None:
        self.snapshots = []
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.closed = True

    def get_info(self):
        return DeviceInfo(0, (0, 1, 0), 5, Capability.STATE_SNAPSHOT)

    def set_state_snapshot(self, snapshot):
        self.snapshots.append(snapshot)


class DeviceCommandTest(unittest.TestCase):
    def test_parses_snapshot_with_default_handyman_identity(self) -> None:
        arguments = build_parser().parse_args(
            [
                "device",
                "snapshot",
                "--selected",
                "3",
                "off",
                "idle",
                "running",
                "needs_approval",
                "completed",
            ]
        )

        self.assertEqual(arguments.vendor_id, 0x8884)
        self.assertEqual(arguments.product_id, 0x0908)
        self.assertEqual(arguments.usage_page, 0xFF60)
        self.assertEqual(arguments.usage_id, 0x61)
        self.assertEqual(arguments.selected, 3)
        self.assertEqual(len(arguments.states), 5)

    def test_parses_complete_non_default_device_identity(self) -> None:
        arguments = build_parser().parse_args(
            [
                "device",
                "info",
                "--vendor-id",
                "0x1234",
                "--product-id",
                "0xabcd",
                "--usage-page",
                "0xff00",
                "--usage-id",
                "0x42",
                "--serial",
                "device-1",
            ]
        )

        self.assertEqual(arguments.vendor_id, 0x1234)
        self.assertEqual(arguments.product_id, 0xABCD)
        self.assertEqual(arguments.usage_page, 0xFF00)
        self.assertEqual(arguments.usage_id, 0x42)
        self.assertEqual(arguments.serial, "device-1")

    def test_prints_device_info(self) -> None:
        output = StringIO()
        transport = RecordingRawHidTransport()
        with patch(
            "agent_console.main.RawHidTransport.connect", return_value=transport
        ):
            run_device_info(DeviceIdentity(0x8884, 0x0908), output_stream=output)

        self.assertEqual(
            output.getvalue(),
            "Protocol 1.0; firmware 0.1.0; slots 5; capabilities 0x0001\n",
        )
        self.assertTrue(transport.closed)

    def test_handshakes_then_applies_snapshot(self) -> None:
        output = StringIO()
        transport = RecordingRawHidTransport()
        states = (
            AgentState.OFF,
            AgentState.IDLE,
            AgentState.RUNNING,
            AgentState.NEEDS_APPROVAL,
            AgentState.COMPLETED,
        )
        with patch(
            "agent_console.main.RawHidTransport.connect", return_value=transport
        ):
            run_device_snapshot(
                DeviceIdentity(0x8884, 0x0908),
                selected_slot=3,
                states=states,
                output_stream=output,
            )

        self.assertEqual(transport.snapshots[0].selected_slot, 3)
        self.assertEqual(transport.snapshots[0].states, states)
        self.assertEqual(output.getvalue(), "State snapshot applied.\n")
        self.assertTrue(transport.closed)


class StartCommandTest(unittest.TestCase):
    def test_keycode_diagnostics_do_not_activate_semantic_profiles(self) -> None:
        class RecordingRawHidOutput:
            def __init__(self, *_args, **kwargs):
                self.control_profiles = kwargs["control_profiles"]

            def start(self):
                pass

            def close(self):
                pass

            def set_selected_agent(self, _slot):
                pass

            def set_agent_state(self, _slot, _state):
                pass

        class EmptyKeyboardInput:
            def __init__(self, **kwargs):
                self.additional_events = kwargs["additional_events"]

            def read_keys(self):
                return iter(())

        configuration = ConsoleConfiguration(
            agents=tuple(AgentSlot(number) for number in range(1, 6)),
            keys={"F13": "agent.select.1"},
            raw_hid=RawHidConfiguration(enabled=True),
            controls=(
                ControlConfiguration(
                    "agent_1",
                    "F13",
                    "agent.select.1",
                    "keyboard",
                    ControlLedConfiguration(4),
                ),
            ),
        )
        raw_outputs = []
        keyboard_inputs = []

        def create_raw_output(*args, **kwargs):
            output = RecordingRawHidOutput(*args, **kwargs)
            raw_outputs.append(output)
            return output

        def create_keyboard_input(**kwargs):
            input_source = EmptyKeyboardInput(**kwargs)
            keyboard_inputs.append(input_source)
            return input_source

        with (
            patch(
                "agent_console.main.YamlConfigurationLoader.load",
                return_value=configuration,
            ),
            patch(
                "agent_console.main.RawHidLedOutput",
                side_effect=create_raw_output,
            ),
            patch(
                "agent_console.main.QuartzKeyboardInput",
                side_effect=create_keyboard_input,
            ),
        ):
            run_bridge(
                None,
                input_mode="keyboard",
                show_keycodes=True,
                output_stream=StringIO(),
            )

        self.assertEqual(raw_outputs[0].control_profiles, ())
        self.assertIsNone(keyboard_inputs[0].additional_events)

    def test_parses_start(self) -> None:
        arguments = build_parser().parse_args(["start"])

        self.assertEqual(arguments.command, "start")
        self.assertEqual(arguments.input, "stdin")
        self.assertFalse(arguments.show_keycodes)
        self.assertEqual(arguments.session_output, "console")
        self.assertIsNone(arguments.hook_port)

    def test_parses_claude_hook_port(self) -> None:
        arguments = build_parser().parse_args(["start", "--hook-port", "8765"])

        self.assertEqual(arguments.hook_port, 8765)

    def test_keeps_claude_hook_port_as_compatibility_alias(self) -> None:
        arguments = build_parser().parse_args(["start", "--claude-hook-port", "8765"])

        self.assertEqual(arguments.hook_port, 8765)

    def test_rejects_out_of_range_claude_hook_port(self) -> None:
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            build_parser().parse_args(["start", "--hook-port", "65536"])

    def test_parses_tmux_session_output(self) -> None:
        arguments = build_parser().parse_args(
            ["start", "--input", "keyboard", "--session-output", "tmux"]
        )

        self.assertEqual(arguments.session_output, "tmux")

    def test_parses_keyboard_diagnostic_input(self) -> None:
        arguments = build_parser().parse_args(
            ["start", "--input", "keyboard", "--show-keycodes"]
        )

        self.assertEqual(arguments.input, "keyboard")
        self.assertTrue(arguments.show_keycodes)

    def test_runs_multiple_keys_until_eof(self) -> None:
        output = StringIO()

        run_bridge(
            packaged_configuration_directory(),
            input_stream=StringIO("F15\nUNKNOWN\nShift+F14\n"),
            output_stream=output,
        )

        self.assertEqual(
            output.getvalue().splitlines(),
            [
                "Bridge started. Enter one key per line; press Ctrl-D to stop.",
                "LED selected agent: 3",
                "Rejected 'UNKNOWN': unmapped key: UNKNOWN",
                "Focus requested: tmux agent-3",
                "Terminal activation requested",
                "Bridge stopped.",
            ],
        )

    def test_uses_and_closes_configured_raw_hid_led_output(self) -> None:
        class RecordingRawHidOutput:
            def __init__(self, *_args, **_kwargs):
                self.started = False
                self.closed = False
                self.selected = []

            def start(self):
                self.started = True

            def close(self):
                self.closed = True

            def set_selected_agent(self, slot):
                self.selected.append(slot)

            def set_agent_state(self, _slot, _state):
                pass

        output = StringIO()
        raw_hid_output = RecordingRawHidOutput()
        configuration = ConsoleConfiguration(
            agents=tuple(
                AgentSlot(
                    number,
                    provider=(AgentProvider.CODEX if number == 3 else None),
                )
                for number in range(1, 6)
            ),
            keys={"F15": "agent.select.3"},
            raw_hid=RawHidConfiguration(enabled=True),
        )
        with (
            patch(
                "agent_console.main.YamlConfigurationLoader.load",
                return_value=configuration,
            ),
            patch(
                "agent_console.main.RawHidLedOutput",
                return_value=raw_hid_output,
            ),
        ):
            run_bridge(
                None,
                input_stream=StringIO("F15\n"),
                output_stream=output,
            )

        self.assertTrue(raw_hid_output.started)
        self.assertTrue(raw_hid_output.closed)
        self.assertEqual(raw_hid_output.selected, [3], output.getvalue())
        self.assertNotIn("LED selected agent", output.getvalue())

    def test_returns_130_when_start_is_interrupted(self) -> None:
        with (
            patch("agent_console.main.sys.platform", "linux"),
            patch("agent_console.main.run_bridge", side_effect=KeyboardInterrupt),
        ):
            self.assertEqual(main(["start"]), 130)

    def test_keyboard_start_exits_safely_before_bridge_without_accessibility(
        self,
    ) -> None:
        class DeniedAssistant:
            @staticmethod
            def accessibility_granted() -> bool:
                return False

        error = StringIO()
        with (
            patch("agent_console.main.sys.platform", "darwin"),
            patch("agent_console.main.MacOSSetupAssistant", DeniedAssistant),
            patch("agent_console.main.run_bridge") as run_bridge_mock,
            redirect_stderr(error),
        ):
            status = main(["start", "--input", "keyboard"])

        self.assertEqual(status, 0)
        run_bridge_mock.assert_not_called()
        self.assertIn("before enabling Raw HID", error.getvalue())

    def test_reports_terminal_as_a_distinct_action(self) -> None:
        output = StringIO()

        run_bridge(
            packaged_configuration_directory(),
            input_stream=StringIO("F15\nShift+F16\n"),
            output_stream=output,
        )

        self.assertIn("Terminal requested: tmux agent-3 at .", output.getvalue())
        self.assertNotIn("Focus requested", output.getvalue())

    def test_reports_agent_as_a_distinct_action(self) -> None:
        output = StringIO()

        run_bridge(
            packaged_configuration_directory(),
            input_stream=StringIO("F15\nShift+F15\n"),
            output_stream=output,
        )

        self.assertIn("Agent requested: tmux agent-3", output.getvalue())
        self.assertNotIn("Terminal requested", output.getvalue())

    def test_reports_diff_as_a_distinct_action(self) -> None:
        output = StringIO()

        run_bridge(
            packaged_configuration_directory(),
            input_stream=StringIO("F15\nShift+F13\n"),
            output_stream=output,
        )

        self.assertIn("Diff requested at .", output.getvalue())

    def test_rejects_keycode_diagnostics_for_stdin(self) -> None:
        with self.assertRaisesRegex(ValueError, "requires --input keyboard"):
            run_bridge(packaged_configuration_directory(), show_keycodes=True)

    @patch.dict("agent_console.adapters.output.tmux_session.os.environ", {}, clear=True)
    def test_allows_persistent_tmux_output_outside_tmux(self) -> None:
        output = StringIO()

        run_bridge(
            packaged_configuration_directory(),
            session_output_mode="tmux",
            input_stream=StringIO(),
            output_stream=output,
        )

        self.assertIn("Bridge started", output.getvalue())
        self.assertIn("Bridge stopped", output.getvalue())


if __name__ == "__main__":
    unittest.main()
