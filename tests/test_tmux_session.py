import subprocess
import unittest
from collections.abc import Sequence
from pathlib import Path

from agent_console.adapters.output.tmux_session import TmuxSessionAdapter
from agent_console.domain.agent import AgentProvider


class RecordingRunner:
    def __init__(
        self,
        return_codes: list[int] | None = None,
        standard_outputs: list[str] | None = None,
        standard_errors: list[str] | None = None,
    ) -> None:
        self.commands: list[list[str]] = []
        self.standard_output_targets: list[int | None] = []
        self._return_codes = iter(return_codes or [])
        self._standard_outputs = iter(standard_outputs or [])
        self._standard_errors = iter(standard_errors or [])

    def __call__(
        self,
        command: Sequence[str],
        *,
        check: bool,
        stderr: int,
        stdout: int | None,
        text: bool,
    ) -> subprocess.CompletedProcess[str]:
        del stderr, text
        self.commands.append(list(command))
        self.standard_output_targets.append(stdout)
        return_code = next(self._return_codes, 0)
        standard_output = next(self._standard_outputs, "")
        standard_error = next(self._standard_errors, "")
        if check and return_code:
            raise subprocess.CalledProcessError(
                return_code,
                command,
                stderr="focus failed",
            )
        return subprocess.CompletedProcess(
            command, return_code, standard_output, standard_error
        )


class MissingExecutableRunner:
    def __call__(
        self,
        command: Sequence[str],
        *,
        check: bool,
        stderr: int,
        stdout: int | None,
        text: bool,
    ) -> subprocess.CompletedProcess[str]:
        del command, check, stderr, stdout, text
        raise FileNotFoundError


class RecordingTerminalLauncher:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str | None]] = []

    def open_tmux(
        self,
        session: str,
        *,
        attach_target: str | None = None,
        status_command=None,
    ) -> None:
        del status_command
        self.calls.append((session, attach_target))


class TmuxSessionAdapterTest(unittest.TestCase):
    def test_focus_opens_terminal_attached_to_agent_when_no_client_exists(self) -> None:
        runner = RecordingRunner(standard_outputs=[""])
        launcher = RecordingTerminalLauncher()
        adapter = TmuxSessionAdapter(
            environment={},
            runner=runner,
            attach_outside_tmux=False,
            terminal_launcher=launcher,
        )

        adapter.focus("agent-1")

        self.assertEqual(launcher.calls, [("agent-1", "agent-1:^")])
        self.assertFalse(any("switch-client" in command for command in runner.commands))

    def test_activates_configured_terminal_application(self) -> None:
        bundle_identifiers: list[str] = []
        adapter = TmuxSessionAdapter(
            terminal_application="wezterm",
            application_activator=lambda bundle_identifier: (
                bundle_identifiers.append(bundle_identifier) or True
            ),
        )

        adapter.activate_terminal()

        self.assertEqual(bundle_identifiers, ["com.github.wez.wezterm"])

    def test_rejects_terminal_activation_failure(self) -> None:
        adapter = TmuxSessionAdapter(
            terminal_application="terminal",
            application_activator=lambda _bundle_identifier: False,
        )

        with self.assertRaisesRegex(ValueError, "could not be activated"):
            adapter.activate_terminal()

    def test_checks_exact_session_existence(self) -> None:
        runner = RecordingRunner(return_codes=[0, 1])
        adapter = TmuxSessionAdapter(environment={}, runner=runner)

        self.assertTrue(adapter.exists("agent-2"))
        self.assertFalse(adapter.exists("agent-4"))

        self.assertEqual(
            runner.commands,
            [
                ["tmux", "has-session", "-t", "=agent-2"],
                ["tmux", "has-session", "-t", "=agent-4"],
            ],
        )

    def test_session_existence_preserves_operational_error(self) -> None:
        adapter = TmuxSessionAdapter(
            environment={},
            runner=RecordingRunner(
                return_codes=[2],
                standard_errors=["server protocol error"],
            ),
        )

        with self.assertRaisesRegex(ValueError, "server protocol error"):
            adapter.exists("agent-2")

    def test_create_preflight_preserves_operational_error(self) -> None:
        adapter = TmuxSessionAdapter(
            environment={},
            runner=RecordingRunner(
                return_codes=[2],
                standard_errors=["server protocol error"],
            ),
            executable_finder=lambda _name: "/usr/local/bin/codex",
        )

        with self.assertRaisesRegex(ValueError, "server protocol error"):
            adapter.validate_create("agent-2", AgentProvider.CODEX, 2)

    def test_creates_detached_agent_session_in_project_directory(self) -> None:
        runner = RecordingRunner(return_codes=[1, 0, 0])
        adapter = TmuxSessionAdapter(
            environment={},
            runner=runner,
            executable_finder=lambda _name: "/usr/local/bin/codex",
        )

        adapter.create("agent-2", Path("/tmp"), AgentProvider.CODEX, 2)

        self.assertEqual(
            runner.commands,
            [
                ["tmux", "has-session", "-t", "=agent-2"],
                [
                    "tmux",
                    "new-session",
                    "-d",
                    "-s",
                    "agent-2",
                    "-n",
                    "agent",
                    "-c",
                    "/tmp",
                    "/usr/bin/env AGENT_DECK_SLOT=2 /usr/local/bin/codex",
                ],
                ["tmux", "has-session", "-t", "=agent-2"],
            ],
        )

    def test_create_rejects_existing_session_or_missing_provider(self) -> None:
        existing = TmuxSessionAdapter(
            environment={},
            runner=RecordingRunner(return_codes=[0]),
            executable_finder=lambda _name: "/bin/claude",
        )
        with self.assertRaisesRegex(ValueError, "already exists"):
            existing.create("agent-3", Path("/tmp"), AgentProvider.CLAUDE, 3)

        missing = TmuxSessionAdapter(
            environment={},
            runner=RecordingRunner(),
            executable_finder=lambda _name: None,
        )
        with self.assertRaisesRegex(ValueError, "was not found"):
            missing.create("agent-3", Path("/tmp"), AgentProvider.CLAUDE, 3)

    def test_create_rejects_provider_that_exits_immediately(self) -> None:
        adapter = TmuxSessionAdapter(
            environment={},
            runner=RecordingRunner(return_codes=[1, 0, 1]),
            executable_finder=lambda _name: "/usr/local/bin/codex",
        )

        with self.assertRaisesRegex(ValueError, "did not remain running"):
            adapter.create("agent-2", Path("/tmp"), AgentProvider.CODEX, 2)

    def test_stops_exact_session(self) -> None:
        runner = RecordingRunner()
        adapter = TmuxSessionAdapter(environment={}, runner=runner)

        adapter.stop("agent-4")

        self.assertEqual(
            runner.commands,
            [["tmux", "kill-session", "-t", "=agent-4"]],
        )

    def test_create_rejects_ambiguous_session_name(self) -> None:
        adapter = TmuxSessionAdapter(environment={}, runner=RecordingRunner())

        with self.assertRaisesRegex(ValueError, "only letters"):
            adapter.create("agent:other", Path("/tmp"), AgentProvider.CODEX, 2)

    def test_attaches_current_terminal_outside_tmux(self) -> None:
        runner = RecordingRunner()
        adapter = TmuxSessionAdapter(environment={}, runner=runner)

        adapter.focus("agent-3")

        self.assertEqual(
            runner.commands,
            [
                ["tmux", "has-session", "-t", "=agent-3"],
                ["tmux", "attach-session", "-t", "=agent-3"],
            ],
        )
        self.assertEqual(runner.standard_output_targets, [None, None])

    def test_switches_current_client_inside_tmux(self) -> None:
        runner = RecordingRunner()
        adapter = TmuxSessionAdapter(environment={"TMUX": "/tmp/tmux"}, runner=runner)

        adapter.focus("agent-3")

        self.assertEqual(
            runner.commands[-1],
            ["tmux", "switch-client", "-t", "=agent-3"],
        )

    def test_terminal_switches_current_client_inside_tmux(self) -> None:
        runner = RecordingRunner()
        adapter = TmuxSessionAdapter(environment={"TMUX": "/tmp/tmux"}, runner=runner)

        adapter.open_terminal("agent-3", Path("/worktrees/agent-3"))

        self.assertEqual(
            runner.commands,
            [
                ["tmux", "has-session", "-t", "=agent-3"],
                [
                    "tmux",
                    "new-window",
                    "-d",
                    "-S",
                    "-n",
                    "terminal",
                    "-c",
                    "/worktrees/agent-3",
                    "-t",
                    "=agent-3:",
                ],
                ["tmux", "switch-client", "-t", "=agent-3:terminal"],
            ],
        )

    def test_agent_switches_to_first_window_inside_tmux(self) -> None:
        runner = RecordingRunner()
        adapter = TmuxSessionAdapter(environment={"TMUX": "/tmp/tmux"}, runner=runner)

        adapter.show_agent("agent-3")

        self.assertEqual(
            runner.commands,
            [
                ["tmux", "has-session", "-t", "=agent-3"],
                ["tmux", "switch-client", "-t", "=agent-3:^"],
            ],
        )

    def test_navigation_keys_target_the_agent_window(self) -> None:
        runner = RecordingRunner()
        adapter = TmuxSessionAdapter(environment={"TMUX": "/tmp/tmux"}, runner=runner)

        adapter.confirm_navigation("agent-3")
        adapter.cancel_navigation("agent-3")

        self.assertEqual(
            runner.commands,
            [
                ["tmux", "has-session", "-t", "=agent-3"],
                ["tmux", "send-keys", "-t", "=agent-3:^", "Enter"],
                ["tmux", "has-session", "-t", "=agent-3"],
                ["tmux", "send-keys", "-t", "=agent-3:^", "Escape"],
            ],
        )

    def test_provider_selectors_use_provider_specific_commands(self) -> None:
        runner = RecordingRunner()
        adapter = TmuxSessionAdapter(environment={"TMUX": "/tmp/tmux"}, runner=runner)

        adapter.open_model_selector("agent-1", AgentProvider.CODEX)
        adapter.open_reasoning_selector("agent-1", AgentProvider.CODEX)
        adapter.open_model_selector("agent-3", AgentProvider.CLAUDE)
        adapter.open_reasoning_selector("agent-3", AgentProvider.CLAUDE)

        self.assertEqual(
            runner.commands,
            [
                ["tmux", "has-session", "-t", "=agent-1"],
                ["tmux", "send-keys", "-t", "=agent-1:^", "C-u"],
                ["tmux", "send-keys", "-t", "=agent-1:^", "-l", "/model"],
                ["tmux", "send-keys", "-t", "=agent-1:^", "Enter"],
                ["tmux", "has-session", "-t", "=agent-1"],
                ["tmux", "send-keys", "-t", "=agent-1:^", "C-u"],
                ["tmux", "send-keys", "-t", "=agent-1:^", "-l", "/model"],
                ["tmux", "send-keys", "-t", "=agent-1:^", "Enter"],
                ["tmux", "send-keys", "-t", "=agent-1:^", "Enter"],
                ["tmux", "has-session", "-t", "=agent-3"],
                ["tmux", "send-keys", "-t", "=agent-3:^", "-l", "/model"],
                ["tmux", "send-keys", "-t", "=agent-3:^", "Enter"],
                ["tmux", "has-session", "-t", "=agent-3"],
                ["tmux", "send-keys", "-t", "=agent-3:^", "-l", "/effort"],
                ["tmux", "send-keys", "-t", "=agent-3:^", "Enter"],
            ],
        )

    def test_permission_shortcuts_are_provider_specific(self) -> None:
        runner = RecordingRunner()
        adapter = TmuxSessionAdapter(environment={"TMUX": "/tmp/tmux"}, runner=runner)

        adapter.accept_permission("agent-1", AgentProvider.CODEX)
        adapter.reject_permission("agent-1", AgentProvider.CODEX)
        adapter.accept_permission("agent-3", AgentProvider.CLAUDE)
        adapter.reject_permission("agent-3", AgentProvider.CLAUDE)

        self.assertEqual(
            runner.commands,
            [
                ["tmux", "has-session", "-t", "=agent-1"],
                ["tmux", "send-keys", "-t", "=agent-1:^", "y"],
                ["tmux", "has-session", "-t", "=agent-1"],
                ["tmux", "send-keys", "-t", "=agent-1:^", "Escape"],
                ["tmux", "has-session", "-t", "=agent-3"],
                ["tmux", "send-keys", "-t", "=agent-3:^", "Enter"],
                ["tmux", "has-session", "-t", "=agent-3"],
                ["tmux", "send-keys", "-t", "=agent-3:^", "Escape"],
            ],
        )

    def test_persistent_agent_targets_first_window_for_captured_client(self) -> None:
        runner = RecordingRunner(standard_outputs=["client-1\n"])
        adapter = TmuxSessionAdapter(
            environment={"TMUX": "/tmp/tmux"},
            runner=runner,
            attach_outside_tmux=False,
        )

        adapter.show_agent("agent-3")

        self.assertEqual(
            runner.commands[-1],
            [
                "tmux",
                "switch-client",
                "-c",
                "client-1",
                "-t",
                "=agent-3:^",
            ],
        )

    def test_terminal_failure_preserves_error_and_does_not_switch(self) -> None:
        runner = RecordingRunner(return_codes=[0, 1])
        adapter = TmuxSessionAdapter(environment={"TMUX": "/tmp/tmux"}, runner=runner)

        with self.assertRaisesRegex(ValueError, "focus failed"):
            adapter.open_terminal("agent-3", Path("/worktrees/agent-3"))

        self.assertEqual(len(runner.commands), 2)

    def test_persistent_terminal_targets_window_for_captured_client(self) -> None:
        runner = RecordingRunner(standard_outputs=["client-1\n"])
        adapter = TmuxSessionAdapter(
            environment={"TMUX": "/tmp/tmux"},
            runner=runner,
            attach_outside_tmux=False,
        )

        adapter.open_terminal("agent-3", Path("/worktrees/agent-3"))

        self.assertEqual(
            runner.commands[-1],
            [
                "tmux",
                "switch-client",
                "-c",
                "client-1",
                "-t",
                "=agent-3:terminal",
            ],
        )

    def test_diff_opens_popup_for_captured_client_and_directory(self) -> None:
        runner = RecordingRunner(standard_outputs=["client-1\n"])
        adapter = TmuxSessionAdapter(
            environment={"TMUX": "/tmp/tmux"},
            runner=runner,
            attach_outside_tmux=False,
        )

        adapter.show_diff(Path("/worktrees/agent-3"))

        self.assertEqual(
            runner.commands[-1],
            [
                "tmux",
                "display-popup",
                "-EE",
                "-c",
                "client-1",
                "-e",
                r"LESSKEY_CONTENT=#command;\e quit",
                "-d",
                "/worktrees/agent-3",
                "-w",
                "90%",
                "-h",
                "90%",
                "-T",
                "Agent Diff",
                "git diff",
            ],
        )

    def test_diff_rejects_nonpersistent_tmux_adapter(self) -> None:
        adapter = TmuxSessionAdapter(
            environment={"TMUX": "/tmp/tmux"},
            runner=RecordingRunner(),
        )

        with self.assertRaisesRegex(ValueError, "persistent bridge"):
            adapter.show_diff(Path("/worktrees/agent-3"))

    def test_persistent_output_resolves_most_recent_attached_client(self) -> None:
        runner = RecordingRunner(
            standard_outputs=[
                "",
                "100|/dev/ttys001|%1\n200|/dev/ttys003|%3\n",
            ]
        )
        adapter = TmuxSessionAdapter(
            environment={},
            runner=runner,
            attach_outside_tmux=False,
        )

        adapter.focus("agent-3")

        self.assertEqual(
            runner.commands,
            [
                ["tmux", "has-session", "-t", "=agent-3"],
                [
                    "tmux",
                    "list-clients",
                    "-F",
                    "#{client_activity}|#{client_name}|#{pane_id}",
                ],
                [
                    "tmux",
                    "switch-client",
                    "-c",
                    "/dev/ttys003",
                    "-t",
                    "=agent-3",
                ],
            ],
        )

    def test_persistent_output_rejects_action_without_attached_client(self) -> None:
        adapter = TmuxSessionAdapter(
            environment={},
            runner=RecordingRunner(),
            attach_outside_tmux=False,
        )

        with self.assertRaisesRegex(ValueError, "no attached client"):
            adapter.focus("agent-3")

    def test_persistent_output_rejects_key_injection_without_attached_client(
        self,
    ) -> None:
        adapter = TmuxSessionAdapter(
            environment={},
            runner=RecordingRunner(),
            attach_outside_tmux=False,
        )

        with self.assertRaisesRegex(ValueError, "no attached client"):
            adapter.confirm_navigation("agent-3")

    def test_persistent_terminal_does_not_mutate_without_attached_client(self) -> None:
        runner = RecordingRunner()
        adapter = TmuxSessionAdapter(
            environment={},
            runner=runner,
            attach_outside_tmux=False,
        )

        with self.assertRaisesRegex(ValueError, "no attached client"):
            adapter.open_terminal("agent-3", Path("/worktrees/agent-3"))

        self.assertEqual(
            runner.commands,
            [
                ["tmux", "has-session", "-t", "=agent-3"],
                [
                    "tmux",
                    "list-clients",
                    "-F",
                    "#{client_activity}|#{client_name}|#{pane_id}",
                ],
            ],
        )

    def test_persistent_client_error_preserves_unrecognized_output(self) -> None:
        runner = RecordingRunner(standard_outputs=["", "malformed output\n"])
        adapter = TmuxSessionAdapter(
            environment={},
            runner=runner,
            attach_outside_tmux=False,
        )

        with self.assertRaisesRegex(ValueError, "malformed output"):
            adapter.confirm_navigation("agent-3")

    def test_persistent_key_requires_visible_agent_pane(self) -> None:
        runner = RecordingRunner(standard_outputs=["", "200|/dev/ttys003|%7\n", "%3\n"])
        adapter = TmuxSessionAdapter(
            environment={},
            runner=runner,
            attach_outside_tmux=False,
        )

        with self.assertRaisesRegex(ValueError, "is not visible"):
            adapter.accept_permission("agent-3", AgentProvider.CODEX)

        self.assertNotIn(
            "send-keys", [part for command in runner.commands for part in command]
        )

    def test_persistent_key_is_sent_to_visible_agent_pane(self) -> None:
        runner = RecordingRunner(
            standard_outputs=["", "200|/dev/ttys003|%3\n", "%3\n", ""]
        )
        adapter = TmuxSessionAdapter(
            environment={},
            runner=runner,
            attach_outside_tmux=False,
        )

        adapter.accept_permission("agent-3", AgentProvider.CODEX)

        self.assertEqual(
            runner.commands[-1],
            ["tmux", "send-keys", "-t", "%3", "y"],
        )

    def test_persistent_output_targets_captured_client_for_every_switch(self) -> None:
        runner = RecordingRunner(standard_outputs=["client-1\n"])
        adapter = TmuxSessionAdapter(
            environment={"TMUX": "/tmp/tmux"},
            runner=runner,
            attach_outside_tmux=False,
        )

        adapter.focus("agent-3")
        adapter.focus("agent-4")

        self.assertEqual(
            runner.commands,
            [
                ["tmux", "display-message", "-p", "#{client_name}"],
                ["tmux", "has-session", "-t", "=agent-3"],
                [
                    "tmux",
                    "switch-client",
                    "-c",
                    "client-1",
                    "-t",
                    "=agent-3",
                ],
                ["tmux", "has-session", "-t", "=agent-4"],
                [
                    "tmux",
                    "switch-client",
                    "-c",
                    "client-1",
                    "-t",
                    "=agent-4",
                ],
            ],
        )
        self.assertEqual(
            runner.standard_output_targets,
            [subprocess.PIPE, None, None, None, None],
        )

    def test_persistent_output_rejects_an_unresolved_client(self) -> None:
        with self.assertRaisesRegex(ValueError, "resolve the launching client"):
            TmuxSessionAdapter(
                environment={"TMUX": "/tmp/tmux"},
                runner=RecordingRunner(),
                attach_outside_tmux=False,
            )

    def test_rejects_missing_session_without_focus_command(self) -> None:
        runner = RecordingRunner(return_codes=[1])
        adapter = TmuxSessionAdapter(environment={}, runner=runner)

        with self.assertRaisesRegex(ValueError, "session check failed"):
            adapter.focus("missing")

        self.assertEqual(len(runner.commands), 1)

    def test_preserves_session_check_error_detail(self) -> None:
        runner = RecordingRunner(return_codes=[1])
        adapter = TmuxSessionAdapter(environment={}, runner=runner)

        with self.assertRaisesRegex(ValueError, "unknown tmux error"):
            adapter.focus("agent-3")

    def test_reports_missing_tmux_executable(self) -> None:
        adapter = TmuxSessionAdapter(environment={}, runner=MissingExecutableRunner())

        with self.assertRaisesRegex(ValueError, "executable was not found"):
            adapter.focus("agent-3")

    def test_passes_session_name_as_single_argument(self) -> None:
        runner = RecordingRunner()
        adapter = TmuxSessionAdapter(environment={}, runner=runner)

        adapter.focus("agent; touch /tmp/unwanted")

        self.assertEqual(
            runner.commands[0],
            ["tmux", "has-session", "-t", "=agent; touch /tmp/unwanted"],
        )

    def test_rejects_blank_session_name(self) -> None:
        adapter = TmuxSessionAdapter(environment={}, runner=RecordingRunner())

        with self.assertRaisesRegex(ValueError, "must not be empty"):
            adapter.focus("  ")

    def test_reports_focus_command_error(self) -> None:
        runner = RecordingRunner(return_codes=[0, 1])
        adapter = TmuxSessionAdapter(environment={}, runner=runner)

        with self.assertRaisesRegex(ValueError, "focus failed"):
            adapter.focus("agent-3")


if __name__ == "__main__":
    unittest.main()
