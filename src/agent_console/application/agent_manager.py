from dataclasses import dataclass, field, replace
from threading import Lock

from agent_console.application.agent_registry import AgentRegistry
from agent_console.application.ports.agent_focus import AgentFocus
from agent_console.application.ports.agent_notification_output import (
    AgentNotificationOutput,
)
from agent_console.application.ports.led_output import LedOutput
from agent_console.application.ports.session_output import SessionOutput
from agent_console.domain.agent import AgentProvider, AgentSlot, AgentState


@dataclass(slots=True)
class AgentManager:
    registry: AgentRegistry
    led_output: LedOutput
    session_output: SessionOutput
    notification_output: AgentNotificationOutput | None = None
    agent_focus: AgentFocus | None = None
    _state_lock: Lock = field(default_factory=Lock, repr=False)
    _navigation_slot: int | None = field(default=None, init=False, repr=False)

    def select(self, slot: int) -> AgentSlot:
        with self._state_lock:
            configured = self.registry.get(slot)
            if configured.provider is None:
                raise ValueError(f"cannot select empty agent slot: {slot}")
            if self._navigation_slot is not None and self._navigation_slot != slot:
                self.led_output.set_navigation_mode(False)
                self._navigation_slot = None
            selected = self.registry.select(slot)
            self.led_output.set_selected_agent(selected.number)
            return selected

    def clear_selection(self) -> None:
        with self._state_lock:
            if self._navigation_slot is not None:
                self.led_output.set_navigation_mode(False)
                self._navigation_slot = None
            self.registry.clear_selection()
            self.led_output.set_selected_agent(None)

    def reload_slots(self, slots: tuple[AgentSlot, ...]) -> None:
        with self._state_lock:
            reloaded: list[AgentSlot] = []
            for slot in slots:
                try:
                    previous = self.registry.get(slot.number)
                except ValueError:
                    previous = None
                if (
                    previous is not None
                    and previous.provider is not None
                    and previous.provider is slot.provider
                ):
                    slot = replace(slot, state=previous.state)
                reloaded.append(slot)
            registry = AgentRegistry.from_slots(reloaded)
            selected = self.registry.selected_agent
            if selected is not None and registry.get(selected).provider is not None:
                registry.select(selected)
            else:
                selected = None
            if self._navigation_slot is not None:
                self.led_output.set_navigation_mode(False)
                self._navigation_slot = None
            self.registry = registry
            for slot in registry.slots():
                self.led_output.set_agent_state(slot.number, slot.state)
            self.led_output.set_selected_agent(selected)

    def update_state(
        self,
        slot: int,
        state: AgentState,
        *,
        expected_provider: AgentProvider | None = None,
    ) -> AgentSlot:
        with self._state_lock:
            configured = self.registry.get(slot)
            if configured.provider is None:
                raise ValueError(f"cannot update state for empty agent slot: {slot}")
            if (
                expected_provider is not None
                and configured.provider is not expected_provider
            ):
                raise ValueError(
                    f"agent slot {slot} uses {configured.provider.value}, "
                    f"not {expected_provider.value}"
                )
            previous = configured.state
            updated = self.registry.set_state(slot, state)
            self.led_output.set_agent_state(slot, state)
            if (
                state is AgentState.COMPLETED
                and previous is not AgentState.COMPLETED
                and self.notification_output is not None
            ):
                self.notification_output.completed(slot)
            return updated

    @property
    def selected_agent(self) -> int | None:
        return self.registry.selected_agent

    def focus_selected(self) -> AgentSlot:
        slot = self._selected_active_agent("focus")
        if self.agent_focus is not None:
            self.agent_focus.focus(slot.number)
        else:
            self.session_output.focus(self._tmux_session(slot))
        self.session_output.activate_terminal()
        return slot

    def open_selected_terminal(self) -> AgentSlot:
        slot = self._selected_active_agent("open a terminal for")
        tmux_session = self._tmux_session(slot)
        working_directory = slot.worktree_path or slot.project_path
        if working_directory is None:
            raise ValueError(
                f"worktree_path or project_path is required for agent slot: "
                f"{slot.number}"
            )
        self.session_output.open_terminal(
            tmux_session,
            working_directory,
        )
        return slot

    def show_selected_agent(self) -> AgentSlot:
        slot = self._selected_active_agent("show")
        self.session_output.show_agent(self._tmux_session(slot))
        return slot

    def show_selected_diff(self) -> AgentSlot:
        slot = self._selected_active_agent("show a diff for")
        working_directory = slot.worktree_path or slot.project_path
        if working_directory is None:
            raise ValueError(
                f"worktree_path or project_path is required for agent slot: "
                f"{slot.number}"
            )
        self.session_output.show_diff(working_directory)
        return slot

    def approve_selected(self) -> AgentSlot:
        return self._send_decision_key(accept=True)

    def deny_selected(self) -> AgentSlot:
        return self._send_decision_key(accept=False)

    def toggle_navigation_mode(self) -> AgentSlot:
        with self._state_lock:
            slot = self._selected_active_agent("toggle navigation mode for")
            enabled = self._navigation_slot != slot.number
            self.session_output.set_navigation_mode(self._tmux_session(slot), enabled)
            self.led_output.set_navigation_mode(enabled)
            self._navigation_slot = slot.number if enabled else None
            return slot

    def open_model_selector(self) -> AgentSlot:
        return self._open_provider_selector(reasoning=False)

    def open_reasoning_selector(self) -> AgentSlot:
        return self._open_provider_selector(reasoning=True)

    def _open_provider_selector(self, *, reasoning: bool) -> AgentSlot:
        description = (
            "open the reasoning selector for"
            if reasoning
            else "open the model selector for"
        )
        with self._state_lock:
            slot = self._selected_active_agent(description)
            tmux_session = self._tmux_session(slot)
            self.session_output.show_agent(tmux_session)
            self.session_output.activate_terminal()
            if reasoning:
                self.session_output.open_reasoning_selector(tmux_session, slot.provider)
            else:
                self.session_output.open_model_selector(tmux_session, slot.provider)
            self.led_output.set_navigation_mode(True)
            self._navigation_slot = slot.number
            return slot

    def _send_decision_key(self, *, accept: bool) -> AgentSlot:
        action = "confirm a decision for" if accept else "go back for"
        with self._state_lock:
            slot = self._selected_active_agent(action)
            tmux_session = self._tmux_session(slot)
            if self._navigation_slot == slot.number:
                if accept:
                    self.session_output.confirm_navigation(tmux_session)
                else:
                    self.session_output.cancel_navigation(tmux_session)
                return slot
            if slot.state is not AgentState.NEEDS_APPROVAL:
                raise ValueError(
                    f"agent slot {slot.number} has no visible permission request or "
                    "active navigation mode"
                )
            if accept:
                self.session_output.accept_permission(tmux_session, slot.provider)
            else:
                self.session_output.reject_permission(tmux_session, slot.provider)
            updated = self.registry.set_state(slot.number, AgentState.RUNNING)
            self.led_output.set_agent_state(slot.number, AgentState.RUNNING)
            return updated

    def _selected_active_agent(self, action: str) -> AgentSlot:
        selected = self.selected_agent
        if selected is None:
            raise ValueError(f"cannot {action} an agent before selecting one")

        slot = self.registry.get(selected)
        if slot.provider is None:
            raise ValueError(f"cannot {action} empty agent slot: {slot.number}")
        return slot

    @staticmethod
    def _tmux_session(slot: AgentSlot) -> str:
        if slot.tmux_session is None:
            raise ValueError(
                f"tmux session is not configured for agent slot: {slot.number}"
            )
        return slot.tmux_session
