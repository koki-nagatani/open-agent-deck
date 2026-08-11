import sys
from dataclasses import dataclass
from typing import TextIO

from agent_console.domain.agent import AgentState


@dataclass(slots=True)
class ConsoleLedOutput:
    stream: TextIO = sys.stdout

    def set_selected_agent(self, slot: int | None) -> None:
        selected = str(slot) if slot is not None else "none"
        print(f"LED selected agent: {selected}", file=self.stream)

    def set_agent_state(self, slot: int, state: AgentState) -> None:
        print(f"LED agent {slot} state: {state.value}", file=self.stream)

    def set_navigation_mode(self, enabled: bool) -> None:
        state = "on" if enabled else "off"
        print(f"LED navigation mode: {state}", file=self.stream)
