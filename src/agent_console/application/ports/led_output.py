from typing import Protocol

from agent_console.domain.agent import AgentState


class LedOutput(Protocol):
    def set_selected_agent(self, slot: int | None) -> None: ...

    def set_agent_state(self, slot: int, state: AgentState) -> None: ...

    def set_navigation_mode(self, enabled: bool) -> None: ...
