import json
import subprocess
import tempfile
import unittest
from io import StringIO
from pathlib import Path

from agent_console.adapters.service.macos_diagnostics import MacOSDiagnosticProbe
from agent_console.application.diagnostics import (
    DiagnosticCheck,
    DiagnosticStatus,
    Doctor,
)
from agent_console.domain.agent import AgentProvider
from agent_console.main import build_parser, run_doctor


class FakeQuartz:
    @staticmethod
    def CGPreflightListenEventAccess() -> bool:
        return True


class FakeHidBackend:
    def enumerate(self, vendor_id: int, product_id: int):
        self.identifiers = (vendor_id, product_id)
        return [{"usage_page": 0xFF60, "usage": 0x61, "serial_number": None}]


class DiagnosticTest(unittest.TestCase):
    def test_running_bridge_proves_accessibility_in_service_context(self) -> None:
        class DeniedQuartz:
            @staticmethod
            def CGPreflightListenEventAccess() -> bool:
                return False

        check = MacOSDiagnosticProbe(
            module_importer=lambda _name: DeniedQuartz,
            bridge_health_checker=lambda: True,
        )._accessibility_check()

        self.assertEqual(check.status, DiagnosticStatus.PASS)
        self.assertIn("background Bridge", check.detail)

    def test_doctor_parser_and_output_status(self) -> None:
        arguments = build_parser().parse_args(["doctor", "--config-dir", "/config"])
        self.assertEqual(arguments.command, "doctor")
        self.assertEqual(arguments.config_dir, Path("/config"))
        self.assertEqual(arguments.hook_port, 8765)

        class Probe:
            def inspect(self, configuration_directory: Path, executable: Path):
                del configuration_directory, executable
                return (
                    DiagnosticCheck("first", DiagnosticStatus.PASS, "ready"),
                    DiagnosticCheck(
                        "second", DiagnosticStatus.FAIL, "missing", "install it"
                    ),
                )

        output = StringIO()
        status = run_doctor(
            Path("/config"),
            doctor=Doctor(Probe()),
            executable=Path("/bin/agent-console"),
            output_stream=output,
        )

        self.assertEqual(status, 1)
        self.assertIn("[PASS] first: ready", output.getvalue())
        self.assertIn("Fix: install it", output.getvalue())
        self.assertIn("1 failed", output.getvalue())

    def test_macos_probe_reports_complete_local_setup(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            configuration = home / "Library/Application Support/Open Agent Deck"
            configuration.mkdir(parents=True)
            (configuration / "agents.yaml").write_text(
                """\
agents:
  1: {provider: codex, project_path: /project, tmux_session: agent-1}
  2: {provider: null}
  3: {provider: claude, project_path: /project, tmux_session: agent-3}
  4: {provider: null}
  5: {provider: null}
device:
  raw_hid:
    enabled: true
terminal:
  application: wezterm
""",
                encoding="utf-8",
            )
            (configuration / "keymap.yaml").write_text(
                "keys:\n  F13: agent.select.1\n",
                encoding="utf-8",
            )
            codex_hooks = home / ".codex/hooks.json"
            codex_hooks.parent.mkdir()
            codex_hooks.write_text(
                json.dumps(
                    {
                        "hooks": {
                            "SessionStart": [
                                {
                                    "hooks": [
                                        {
                                            "type": "command",
                                            "command": "agent-console codex hook --port 8765",
                                        }
                                    ]
                                }
                            ]
                        }
                    }
                ),
                encoding="utf-8",
            )
            claude_settings = home / ".claude/settings.json"
            claude_settings.parent.mkdir()
            claude_settings.write_text(
                json.dumps(
                    {
                        "hooks": {
                            "Stop": [
                                {
                                    "hooks": [
                                        {
                                            "type": "http",
                                            "url": "http://127.0.0.1:8765/hooks/claude/3",
                                        }
                                    ]
                                }
                            ]
                        }
                    }
                ),
                encoding="utf-8",
            )
            plist = home / "Library/LaunchAgents/com.openagentdeck.bridge.plist"
            plist.parent.mkdir(parents=True)
            plist.touch()

            def runner(command, **_options):
                if command[:2] == ["launchctl", "print"]:
                    return subprocess.CompletedProcess(
                        command, 0, "state = running\n", ""
                    )
                return subprocess.CompletedProcess(
                    command, 0, f"{Path(command[0]).name} 1.0\n", ""
                )

            probe = MacOSDiagnosticProbe(
                home=home,
                executable_finder=lambda name: f"/usr/local/bin/{name}",
                runner=runner,
                module_importer=lambda _name: FakeQuartz,
                hid_backend_factory=FakeHidBackend,
            )

            checks = probe.inspect(
                configuration,
                home / "Library/Application Support/Open Agent Deck/bin/agent-console",
            )

        self.assertTrue(checks)
        self.assertFalse(any(check.status is DiagnosticStatus.FAIL for check in checks))
        self.assertIn(
            "codex-hook-sources",
            {check.name for check in checks if check.status is DiagnosticStatus.WARN},
        )
        self.assertIn("codex-hook-1", {check.name for check in checks})
        self.assertIn("claude-hook-3", {check.name for check in checks})

    def test_tmux_uses_its_supported_version_flag(self) -> None:
        commands: list[list[str]] = []

        def runner(command, **_options):
            commands.append(list(command))
            return subprocess.CompletedProcess(command, 0, "tmux 3.7\n", "")

        check = MacOSDiagnosticProbe(
            executable_finder=lambda _name: "/usr/bin/tmux",
            runner=runner,
        )._executable_check("tmux", required=True)

        self.assertEqual(check.status, DiagnosticStatus.PASS)
        self.assertEqual(commands, [["/usr/bin/tmux", "-V"]])

    def test_invalid_configuration_stops_dependent_checks(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            configuration = Path(directory)
            (configuration / "agents.yaml").write_text("agents: invalid\n")
            (configuration / "keymap.yaml").write_text("keys: invalid\n")
            probe = MacOSDiagnosticProbe(
                home=configuration,
                module_importer=lambda _name: FakeQuartz,
            )

            checks = probe.inspect(configuration, Path("/bin/agent-console"))

        self.assertEqual(checks[-1].name, "configuration")
        self.assertEqual(checks[-1].status, DiagnosticStatus.FAIL)

    def test_invalid_yaml_does_not_echo_source_content(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            configuration = Path(directory)
            secret = "secret-project-path"
            (configuration / "agents.yaml").write_text(
                f"agents:\n  1: [{secret}\n",
                encoding="utf-8",
            )
            (configuration / "keymap.yaml").write_text(
                "keys:\n  F13: agent.select.1\n",
                encoding="utf-8",
            )

            checks = MacOSDiagnosticProbe(home=configuration).inspect(
                configuration,
                Path("/bin/agent-console"),
            )

        self.assertNotIn(secret, checks[-1].detail)

    def test_hook_matching_requires_exact_slot_and_shape(self) -> None:
        probe = MacOSDiagnosticProbe()
        self.assertFalse(
            probe._has_hook(
                provider=AgentProvider.CODEX,
                slot=1,
                strings=("agent-console codex hook --slot 10",),
            )
        )
        self.assertTrue(
            probe._has_hook(
                provider=AgentProvider.CODEX,
                slot=2,
                strings=("agent-console codex hook --port 8765",),
            )
        )
        self.assertTrue(
            probe._has_hook(
                provider=AgentProvider.CODEX,
                slot=1,
                strings=("/path/agent-console codex hook --slot=1 --port 8765",),
            )
        )
        self.assertFalse(
            probe._has_hook(
                provider=AgentProvider.CLAUDE,
                slot=1,
                strings=("http://127.0.0.1:8765/hooks/claude/10",),
            )
        )

    def test_codex_relay_route_strictly_validates_arguments(self) -> None:
        route = MacOSDiagnosticProbe._codex_relay_route

        self.assertEqual(
            route("agent-console codex hook --port 8765"), ("dynamic", None)
        )
        self.assertEqual(
            route("/usr/local/bin/agent-console codex hook --slot=2 --port=8765"),
            ("slot", 2),
        )
        for command in (
            "agent-console codex hook garbage",
            "agent-console codex hook --bogus",
            "agent-console codex hook --slot 0",
            "agent-console codex hook --slot 1 --slot 2",
            "agent-console codex hook --port 8765 --port 8766",
        ):
            self.assertEqual(route(command), ("invalid", None))

    def test_codex_dynamic_and_legacy_relays_are_a_failure(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            hooks = home / ".codex/hooks.json"
            hooks.parent.mkdir()
            hooks.write_text(
                json.dumps(
                    {
                        "hooks": {
                            "SessionStart": [
                                {
                                    "hooks": [
                                        {
                                            "type": "command",
                                            "command": "agent-console codex hook --port 8765",
                                        },
                                        {
                                            "type": "command",
                                            "command": "agent-console codex hook --slot 1 --port 8765",
                                        },
                                    ]
                                }
                            ]
                        }
                    }
                ),
                encoding="utf-8",
            )
            checks = MacOSDiagnosticProbe(home=home)._hook_checks(())

        conflict = next(
            check for check in checks if check.name == "codex-hook-conflicts"
        )
        self.assertEqual(conflict.status, DiagnosticStatus.FAIL)

    def test_codex_description_is_not_treated_as_a_hook(self) -> None:
        document = {
            "description": "agent-console codex hook --port 8765",
            "disabled_example": {
                "command": "agent-console codex hook --slot 1",
            },
            "hooks": {},
        }

        self.assertEqual(tuple(MacOSDiagnosticProbe._codex_hook_commands(document)), ())

    def test_claude_dynamic_command_routes_every_configured_slot(self) -> None:
        document = {
            "hooks": {
                "Stop": [
                    {
                        "hooks": [
                            {
                                "type": "command",
                                "command": "agent-console claude hook --port 8765",
                            }
                        ]
                    }
                ]
            }
        }
        values = tuple(
            MacOSDiagnosticProbe._provider_hook_values(document, AgentProvider.CLAUDE)
        )

        self.assertTrue(MacOSDiagnosticProbe._has_hook(AgentProvider.CLAUDE, 2, values))

    def test_claude_dynamic_and_fixed_http_relays_are_a_failure(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            settings = home / ".claude/settings.json"
            settings.parent.mkdir()
            settings.write_text(
                json.dumps(
                    {
                        "hooks": {
                            "Stop": [
                                {
                                    "hooks": [
                                        {
                                            "type": "command",
                                            "command": "agent-console claude hook --port 8765",
                                        },
                                        {
                                            "type": "http",
                                            "url": "http://127.0.0.1:8765/hooks/claude/3",
                                        },
                                    ]
                                }
                            ]
                        }
                    }
                ),
                encoding="utf-8",
            )
            checks = MacOSDiagnosticProbe(home=home)._hook_checks(())

        conflict = next(
            check for check in checks if check.name == "claude-hook-conflicts"
        )
        self.assertEqual(conflict.status, DiagnosticStatus.FAIL)

    def test_claude_dynamic_and_explicit_commands_are_a_failure(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            settings = home / ".claude/settings.json"
            settings.parent.mkdir()
            settings.write_text(
                json.dumps(
                    {
                        "hooks": {
                            "Stop": [
                                {
                                    "hooks": [
                                        {
                                            "type": "command",
                                            "command": "agent-console claude hook --port 8765",
                                        },
                                        {
                                            "type": "command",
                                            "command": "agent-console claude hook --slot 1 --port 8765",
                                        },
                                    ]
                                }
                            ]
                        }
                    }
                ),
                encoding="utf-8",
            )

            checks = MacOSDiagnosticProbe(home=home)._hook_checks(())

        self.assertEqual(
            next(
                check for check in checks if check.name == "claude-hook-conflicts"
            ).status,
            DiagnosticStatus.FAIL,
        )

    def test_claude_remote_http_url_is_not_a_valid_deck_hook(self) -> None:
        for url in (
            "https://evil.example/hooks/claude/3",
            "http://localhost/hooks/claude/3",
        ):
            with self.subTest(url=url):
                self.assertFalse(
                    MacOSDiagnosticProbe._has_hook(
                        AgentProvider.CLAUDE,
                        3,
                        (url,),
                    )
                )

    def test_service_timeout_becomes_failed_check(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            plist = home / "Library/LaunchAgents/com.openagentdeck.bridge.plist"
            plist.parent.mkdir(parents=True)
            plist.touch()

            def timeout_runner(*_args, **_kwargs):
                raise subprocess.TimeoutExpired(["launchctl", "print"], 3)

            check = MacOSDiagnosticProbe(
                home=home,
                runner=timeout_runner,
            )._service_check(Path("/bin/agent-console"))

        self.assertEqual(check.status, DiagnosticStatus.FAIL)
        self.assertIn("timed out", check.detail)

    def test_loaded_inactive_service_is_reported_as_stopped(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            plist = home / "Library/LaunchAgents/com.openagentdeck.bridge.plist"
            plist.parent.mkdir(parents=True)
            plist.touch()

            def runner(*_args, **_kwargs):
                return subprocess.CompletedProcess([], 0, "state = exited\n", "")

            check = MacOSDiagnosticProbe(home=home, runner=runner)._service_check(
                Path("/bin/agent-console")
            )

        self.assertEqual(check.status, DiagnosticStatus.FAIL)
        self.assertEqual(check.detail, "installed but stopped")
