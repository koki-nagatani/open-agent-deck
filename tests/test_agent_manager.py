import unittest
from pathlib import Path
from threading import Event, Thread

from agent_console.application.agent_manager import AgentManager
from agent_console.application.agent_registry import AgentRegistry
from agent_console.domain.agent import AgentProvider, AgentSlot, AgentState


class RecordingLedOutput:
    def __init__(self) -> None:
        self.selected: list[int | None] = []
        self.states: list[tuple[int, AgentState]] = []
        self.navigation_modes: list[bool] = []

    def set_selected_agent(self, slot: int | None) -> None:
        self.selected.append(slot)

    def set_agent_state(self, slot: int, state: AgentState) -> None:
        self.states.append((slot, state))

    def set_navigation_mode(self, enabled: bool) -> None:
        self.navigation_modes.append(enabled)


class RecordingSessionOutput:
    def __init__(self) -> None:
        self.focused: list[str] = []
        self.agents: list[str] = []
        self.terminals: list[tuple[str, Path]] = []
        self.diffs: list[Path] = []
        self.navigation_modes: list[tuple[str, bool]] = []
        self.navigation_confirms: list[str] = []
        self.navigation_cancels: list[str] = []
        self.permission_accepts: list[tuple[str, AgentProvider]] = []
        self.permission_rejects: list[tuple[str, AgentProvider]] = []
        self.navigation_mode_error: ValueError | None = None
        self.permission_error: ValueError | None = None
        self.model_selectors: list[tuple[str, AgentProvider]] = []
        self.reasoning_selectors: list[tuple[str, AgentProvider]] = []
        self.terminal_activations = 0

    def focus(self, tmux_session: str) -> None:
        self.focused.append(tmux_session)

    def show_agent(self, tmux_session: str) -> None:
        self.agents.append(tmux_session)

    def open_terminal(self, tmux_session: str, working_directory: Path) -> None:
        self.terminals.append((tmux_session, working_directory))

    def show_diff(self, working_directory: Path) -> None:
        self.diffs.append(working_directory)

    def set_navigation_mode(self, tmux_session: str, enabled: bool) -> None:
        if self.navigation_mode_error is not None:
            raise self.navigation_mode_error
        self.navigation_modes.append((tmux_session, enabled))

    def accept_permission(self, tmux_session: str, provider: AgentProvider) -> None:
        if self.permission_error is not None:
            raise self.permission_error
        self.permission_accepts.append((tmux_session, provider))

    def reject_permission(self, tmux_session: str, provider: AgentProvider) -> None:
        if self.permission_error is not None:
            raise self.permission_error
        self.permission_rejects.append((tmux_session, provider))

    def confirm_navigation(self, tmux_session: str) -> None:
        self.navigation_confirms.append(tmux_session)

    def cancel_navigation(self, tmux_session: str) -> None:
        self.navigation_cancels.append(tmux_session)

    def activate_terminal(self) -> None:
        self.terminal_activations += 1

    def open_model_selector(self, tmux_session: str, provider: AgentProvider) -> None:
        self.model_selectors.append((tmux_session, provider))

    def open_reasoning_selector(
        self, tmux_session: str, provider: AgentProvider
    ) -> None:
        self.reasoning_selectors.append((tmux_session, provider))


class RecordingNotificationOutput:
    def __init__(self) -> None:
        self.completed_slots: list[int] = []

    def completed(self, slot: int) -> None:
        self.completed_slots.append(slot)


class RecordingAgentFocus:
    def __init__(self) -> None:
        self.slots: list[int] = []

    def focus(self, slot: int) -> AgentSlot:
        self.slots.append(slot)
        return AgentSlot(slot, AgentProvider.CLAUDE)


class AgentManagerTest(unittest.TestCase):
    def test_provider_selectors_enable_navigation_after_opening(self) -> None:
        led = RecordingLedOutput()
        session = RecordingSessionOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [
                    AgentSlot(
                        3,
                        AgentProvider.CLAUDE,
                        tmux_session="agent-3",
                    )
                ]
            ),
            led_output=led,
            session_output=session,
        )
        manager.select(3)

        manager.open_model_selector()
        manager.open_reasoning_selector()

        self.assertEqual(session.model_selectors, [("agent-3", AgentProvider.CLAUDE)])
        self.assertEqual(
            session.reasoning_selectors, [("agent-3", AgentProvider.CLAUDE)]
        )
        self.assertEqual(led.navigation_modes, [True, True])
        self.assertEqual(session.terminal_activations, 2)
        self.assertEqual(session.agents, ["agent-3", "agent-3"])

    def test_empty_slot_selection_is_rejected_without_changing_led(self) -> None:
        led = RecordingLedOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [AgentSlot(1, AgentProvider.CODEX), AgentSlot(5)]
            ),
            led_output=led,
            session_output=RecordingSessionOutput(),
        )
        manager.select(1)

        with self.assertRaisesRegex(ValueError, "cannot select empty agent slot: 5"):
            manager.select(5)

        self.assertEqual(manager.selected_agent, 1)
        self.assertEqual(led.selected, [1])

    def test_reload_adds_slot_and_preserves_existing_runtime_state(self) -> None:
        led = RecordingLedOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [
                    AgentSlot(1, AgentProvider.CODEX, state=AgentState.RUNNING),
                    AgentSlot(2),
                ]
            ),
            led_output=led,
            session_output=RecordingSessionOutput(),
        )
        manager.select(1)

        manager.reload_slots(
            (
                AgentSlot(1, AgentProvider.CODEX),
                AgentSlot(2, AgentProvider.CLAUDE, tmux_session="agent-2"),
            )
        )

        self.assertEqual(manager.registry.get(1).state, AgentState.RUNNING)
        self.assertEqual(manager.registry.get(2).provider, AgentProvider.CLAUDE)
        self.assertEqual(manager.selected_agent, 1)
        self.assertIn((2, AgentState.OFF), led.states)

    def test_reload_clears_selection_when_selected_slot_is_removed(self) -> None:
        led = RecordingLedOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [AgentSlot(1, AgentProvider.CODEX), AgentSlot(2)]
            ),
            led_output=led,
            session_output=RecordingSessionOutput(),
        )
        manager.select(1)

        manager.reload_slots((AgentSlot(1), AgentSlot(2)))

        self.assertIsNone(manager.selected_agent)
        self.assertEqual(led.selected[-1], None)

    def test_focus_uses_agent_focus_operation_when_configured(self) -> None:
        focus = RecordingAgentFocus()
        session = RecordingSessionOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [
                    AgentSlot(
                        3,
                        provider=AgentProvider.CLAUDE,
                        tmux_session="agent-3",
                    )
                ]
            ),
            led_output=RecordingLedOutput(),
            session_output=session,
            agent_focus=focus,
        )
        manager.select(3)

        manager.focus_selected()

        self.assertEqual(focus.slots, [3])
        self.assertEqual(session.terminal_activations, 1)
        self.assertEqual(session.focused, [])

    def test_navigation_mode_gates_confirm_and_back(self) -> None:
        session = RecordingSessionOutput()
        led = RecordingLedOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [
                    AgentSlot(
                        3,
                        provider=AgentProvider.CODEX,
                        tmux_session="agent-3",
                    )
                ]
            ),
            led_output=led,
            session_output=session,
        )
        manager.select(3)

        with self.assertRaisesRegex(ValueError, "active navigation mode"):
            manager.approve_selected()

        manager.toggle_navigation_mode()
        manager.approve_selected()
        manager.deny_selected()
        manager.toggle_navigation_mode()

        self.assertEqual(
            session.navigation_modes,
            [("agent-3", True), ("agent-3", False)],
        )
        self.assertEqual(session.navigation_confirms, ["agent-3"])
        self.assertEqual(session.navigation_cancels, ["agent-3"])
        self.assertEqual(led.navigation_modes, [True, False])

    def test_visible_permission_uses_provider_shortcuts_outside_navigation(
        self,
    ) -> None:
        session = RecordingSessionOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [
                    AgentSlot(
                        3,
                        provider=AgentProvider.CODEX,
                        tmux_session="agent-3",
                        state=AgentState.NEEDS_APPROVAL,
                    )
                ]
            ),
            led_output=RecordingLedOutput(),
            session_output=session,
        )
        manager.select(3)

        manager.approve_selected()
        manager.update_state(3, AgentState.NEEDS_APPROVAL)
        manager.deny_selected()

        self.assertEqual(
            session.permission_accepts,
            [("agent-3", AgentProvider.CODEX)],
        )
        self.assertEqual(
            session.permission_rejects,
            [("agent-3", AgentProvider.CODEX)],
        )

    def test_visible_permission_is_consumed_after_one_successful_key(self) -> None:
        session = RecordingSessionOutput()
        led = RecordingLedOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [
                    AgentSlot(
                        3,
                        provider=AgentProvider.CODEX,
                        tmux_session="agent-3",
                        state=AgentState.NEEDS_APPROVAL,
                    )
                ]
            ),
            led_output=led,
            session_output=session,
        )
        manager.select(3)

        manager.approve_selected()
        with self.assertRaisesRegex(ValueError, "no visible permission request"):
            manager.approve_selected()

        self.assertEqual(session.permission_accepts, [("agent-3", AgentProvider.CODEX)])
        self.assertEqual(led.states, [(3, AgentState.RUNNING)])

    def test_failed_permission_key_preserves_attention_gate(self) -> None:
        session = RecordingSessionOutput()
        session.permission_error = ValueError("tmux send failed")
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [
                    AgentSlot(
                        3,
                        provider=AgentProvider.CODEX,
                        tmux_session="agent-3",
                        state=AgentState.NEEDS_APPROVAL,
                    )
                ]
            ),
            led_output=RecordingLedOutput(),
            session_output=session,
        )
        manager.select(3)

        with self.assertRaisesRegex(ValueError, "tmux send failed"):
            manager.approve_selected()

        self.assertIs(manager.registry.get(3).state, AgentState.NEEDS_APPROVAL)

    def test_selecting_another_agent_exits_navigation_mode(self) -> None:
        led = RecordingLedOutput()
        session = RecordingSessionOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [
                    AgentSlot(2, provider=AgentProvider.CODEX, tmux_session="agent-2"),
                    AgentSlot(3, provider=AgentProvider.CODEX, tmux_session="agent-3"),
                ]
            ),
            led_output=led,
            session_output=session,
        )
        manager.select(3)
        manager.toggle_navigation_mode()

        manager.select(2)

        with self.assertRaisesRegex(ValueError, "active navigation mode"):
            manager.approve_selected()
        self.assertEqual(led.navigation_modes, [True, False])

    def test_failed_navigation_activation_does_not_enable_input(self) -> None:
        session = RecordingSessionOutput()
        session.navigation_mode_error = ValueError("tmux session missing")
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [
                    AgentSlot(
                        3,
                        provider=AgentProvider.CODEX,
                        tmux_session="agent-3",
                    )
                ]
            ),
            led_output=RecordingLedOutput(),
            session_output=session,
        )
        manager.select(3)

        with self.assertRaisesRegex(ValueError, "tmux session missing"):
            manager.toggle_navigation_mode()
        session.navigation_mode_error = None

        with self.assertRaisesRegex(ValueError, "active navigation mode"):
            manager.approve_selected()

        self.assertEqual(session.navigation_confirms, [])

    def test_updates_agent_state_and_led_output(self) -> None:
        led = RecordingLedOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [AgentSlot(3, provider=AgentProvider.CLAUDE)]
            ),
            led_output=led,
            session_output=RecordingSessionOutput(),
        )

        updated = manager.update_state(3, AgentState.RUNNING)

        self.assertEqual(updated.state, AgentState.RUNNING)
        self.assertEqual(manager.registry.get(3).state, AgentState.RUNNING)
        self.assertEqual(led.states, [(3, AgentState.RUNNING)])

    def test_notifies_once_when_agent_transitions_to_completed(self) -> None:
        notification = RecordingNotificationOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [AgentSlot(3, provider=AgentProvider.CLAUDE)]
            ),
            led_output=RecordingLedOutput(),
            session_output=RecordingSessionOutput(),
            notification_output=notification,
        )

        manager.update_state(3, AgentState.RUNNING)
        manager.update_state(3, AgentState.COMPLETED)
        manager.update_state(3, AgentState.COMPLETED)

        self.assertEqual(notification.completed_slots, [3])

    def test_notifies_again_after_a_new_run_completes(self) -> None:
        notification = RecordingNotificationOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [AgentSlot(3, provider=AgentProvider.CLAUDE)]
            ),
            led_output=RecordingLedOutput(),
            session_output=RecordingSessionOutput(),
            notification_output=notification,
        )

        for state in (
            AgentState.COMPLETED,
            AgentState.RUNNING,
            AgentState.COMPLETED,
        ):
            manager.update_state(3, state)

        self.assertEqual(notification.completed_slots, [3, 3])

    def test_rejects_state_update_for_empty_slot(self) -> None:
        manager = AgentManager(
            registry=AgentRegistry.from_slots([AgentSlot(3)]),
            led_output=RecordingLedOutput(),
            session_output=RecordingSessionOutput(),
        )

        with self.assertRaisesRegex(ValueError, "empty agent slot"):
            manager.update_state(3, AgentState.RUNNING)

    def test_rejects_claude_state_for_codex_slot(self) -> None:
        led = RecordingLedOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [AgentSlot(3, provider=AgentProvider.CODEX)]
            ),
            led_output=led,
            session_output=RecordingSessionOutput(),
        )

        with self.assertRaisesRegex(ValueError, "uses codex, not claude"):
            manager.update_state(
                3,
                AgentState.RUNNING,
                expected_provider=AgentProvider.CLAUDE,
            )

        self.assertEqual(manager.registry.get(3).state, AgentState.OFF)
        self.assertEqual(led.states, [])

    def test_selects_agent_and_updates_led_port(self) -> None:
        led = RecordingLedOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [AgentSlot(3, provider=AgentProvider.CODEX)]
            ),
            led_output=led,
            session_output=RecordingSessionOutput(),
        )

        selected = manager.select(3)

        self.assertEqual(selected, AgentSlot(3, provider=AgentProvider.CODEX))
        self.assertEqual(manager.selected_agent, 3)
        self.assertEqual(led.selected, [3])

    def test_clears_selection_and_navigation_display(self) -> None:
        led = RecordingLedOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [AgentSlot(3, provider=AgentProvider.CODEX, tmux_session="agent-3")]
            ),
            led_output=led,
            session_output=RecordingSessionOutput(),
        )
        manager.select(3)
        manager.toggle_navigation_mode()

        manager.clear_selection()

        self.assertIsNone(manager.selected_agent)
        self.assertEqual(led.selected, [3, None])
        self.assertEqual(led.navigation_modes, [True, False])

    def test_clear_waits_for_navigation_transition_and_wins(self) -> None:
        entered = Event()
        release = Event()

        class BlockingSessionOutput(RecordingSessionOutput):
            def set_navigation_mode(self, tmux_session: str, enabled: bool) -> None:
                entered.set()
                release.wait(timeout=1)
                super().set_navigation_mode(tmux_session, enabled)

        led = RecordingLedOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [AgentSlot(3, provider=AgentProvider.CODEX, tmux_session="agent-3")]
            ),
            led_output=led,
            session_output=BlockingSessionOutput(),
        )
        manager.select(3)
        toggle = Thread(target=manager.toggle_navigation_mode)
        clear = Thread(target=manager.clear_selection)

        toggle.start()
        self.assertTrue(entered.wait(timeout=1))
        clear.start()
        self.assertTrue(clear.is_alive())
        release.set()
        toggle.join(timeout=1)
        clear.join(timeout=1)

        self.assertFalse(toggle.is_alive())
        self.assertFalse(clear.is_alive())
        self.assertIsNone(manager.selected_agent)
        self.assertEqual(led.navigation_modes, [True, False])

    def test_rejects_slot_outside_console_range(self) -> None:
        manager = AgentManager(
            registry=AgentRegistry.from_slots([AgentSlot(3)]),
            led_output=RecordingLedOutput(),
            session_output=RecordingSessionOutput(),
        )

        with self.assertRaisesRegex(ValueError, "not configured"):
            manager.select(6)

    def test_focuses_selected_agent_tmux_session(self) -> None:
        session = RecordingSessionOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [
                    AgentSlot(
                        3,
                        provider=AgentProvider.CLAUDE,
                        tmux_session="agent-3",
                    )
                ]
            ),
            led_output=RecordingLedOutput(),
            session_output=session,
        )

        manager.select(3)
        focused = manager.focus_selected()

        self.assertEqual(focused.number, 3)
        self.assertEqual(session.focused, ["agent-3"])

    def test_rejects_focus_before_agent_selection(self) -> None:
        manager = AgentManager(
            registry=AgentRegistry.from_slots([]),
            led_output=RecordingLedOutput(),
            session_output=RecordingSessionOutput(),
        )

        with self.assertRaisesRegex(ValueError, "before selecting"):
            manager.focus_selected()

    def test_rejects_selecting_empty_slot_before_focus(self) -> None:
        manager = AgentManager(
            registry=AgentRegistry.from_slots([AgentSlot(3)]),
            led_output=RecordingLedOutput(),
            session_output=RecordingSessionOutput(),
        )
        with self.assertRaisesRegex(ValueError, "empty agent slot"):
            manager.select(3)

    def test_rejects_focus_without_tmux_session(self) -> None:
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [AgentSlot(3, provider=AgentProvider.CODEX)]
            ),
            led_output=RecordingLedOutput(),
            session_output=RecordingSessionOutput(),
        )
        manager.select(3)

        with self.assertRaisesRegex(ValueError, "tmux session is not configured"):
            manager.focus_selected()

    def test_opens_selected_agent_terminal(self) -> None:
        session = RecordingSessionOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [
                    AgentSlot(
                        3,
                        provider=AgentProvider.CODEX,
                        worktree_path=Path("/tmp/agent-3-worktree"),
                        tmux_session="agent-3",
                    )
                ]
            ),
            led_output=RecordingLedOutput(),
            session_output=session,
        )

        manager.select(3)
        opened = manager.open_selected_terminal()

        self.assertEqual(opened.number, 3)
        self.assertEqual(session.focused, [])
        self.assertEqual(
            session.terminals,
            [("agent-3", Path("/tmp/agent-3-worktree"))],
        )

    def test_shows_selected_agent_window(self) -> None:
        session = RecordingSessionOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [
                    AgentSlot(
                        3,
                        provider=AgentProvider.CODEX,
                        tmux_session="agent-3",
                    )
                ]
            ),
            led_output=RecordingLedOutput(),
            session_output=session,
        )
        manager.select(3)

        shown = manager.show_selected_agent()

        self.assertEqual(shown.number, 3)
        self.assertEqual(session.agents, ["agent-3"])

    def test_rejects_terminal_before_agent_selection(self) -> None:
        manager = AgentManager(
            registry=AgentRegistry.from_slots([]),
            led_output=RecordingLedOutput(),
            session_output=RecordingSessionOutput(),
        )

        with self.assertRaisesRegex(ValueError, "before selecting"):
            manager.open_selected_terminal()

    def test_terminal_falls_back_to_project_path(self) -> None:
        session = RecordingSessionOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [
                    AgentSlot(
                        3,
                        provider=AgentProvider.CODEX,
                        project_path=Path("/projects/agent-3"),
                        tmux_session="agent-3",
                    )
                ]
            ),
            led_output=RecordingLedOutput(),
            session_output=session,
        )
        manager.select(3)

        manager.open_selected_terminal()

        self.assertEqual(
            session.terminals,
            [("agent-3", Path("/projects/agent-3"))],
        )

    def test_rejects_selecting_empty_slot_before_terminal(self) -> None:
        session = RecordingSessionOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots([AgentSlot(3)]),
            led_output=RecordingLedOutput(),
            session_output=session,
        )
        with self.assertRaisesRegex(ValueError, "empty agent slot"):
            manager.select(3)

        self.assertEqual(session.terminals, [])

    def test_rejects_terminal_without_a_working_directory(self) -> None:
        session = RecordingSessionOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [
                    AgentSlot(
                        3,
                        provider=AgentProvider.CODEX,
                        tmux_session="agent-3",
                    )
                ]
            ),
            led_output=RecordingLedOutput(),
            session_output=session,
        )
        manager.select(3)

        with self.assertRaisesRegex(ValueError, "worktree_path or project_path"):
            manager.open_selected_terminal()

        self.assertEqual(session.terminals, [])

    def test_rejects_terminal_without_tmux_session_or_output(self) -> None:
        session = RecordingSessionOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [AgentSlot(3, provider=AgentProvider.CODEX)]
            ),
            led_output=RecordingLedOutput(),
            session_output=session,
        )
        manager.select(3)

        with self.assertRaisesRegex(ValueError, "tmux session is not configured"):
            manager.open_selected_terminal()

        self.assertEqual(session.terminals, [])

    def test_shows_diff_from_worktree_path(self) -> None:
        session = RecordingSessionOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [
                    AgentSlot(
                        3,
                        provider=AgentProvider.CODEX,
                        project_path=Path("/projects/agent-3"),
                        worktree_path=Path("/worktrees/agent-3"),
                    )
                ]
            ),
            led_output=RecordingLedOutput(),
            session_output=session,
        )
        manager.select(3)

        shown = manager.show_selected_diff()

        self.assertEqual(shown.number, 3)
        self.assertEqual(session.diffs, [Path("/worktrees/agent-3")])

    def test_diff_falls_back_to_project_path(self) -> None:
        session = RecordingSessionOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [
                    AgentSlot(
                        3,
                        provider=AgentProvider.CODEX,
                        project_path=Path("/projects/agent-3"),
                    )
                ]
            ),
            led_output=RecordingLedOutput(),
            session_output=session,
        )
        manager.select(3)

        manager.show_selected_diff()

        self.assertEqual(session.diffs, [Path("/projects/agent-3")])

    def test_rejects_diff_without_a_working_directory(self) -> None:
        session = RecordingSessionOutput()
        manager = AgentManager(
            registry=AgentRegistry.from_slots(
                [AgentSlot(3, provider=AgentProvider.CODEX)]
            ),
            led_output=RecordingLedOutput(),
            session_output=session,
        )
        manager.select(3)

        with self.assertRaisesRegex(ValueError, "worktree_path or project_path"):
            manager.show_selected_diff()

        self.assertEqual(session.diffs, [])


if __name__ == "__main__":
    unittest.main()
