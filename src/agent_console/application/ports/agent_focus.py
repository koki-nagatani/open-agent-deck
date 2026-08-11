from typing import Protocol

from agent_console.domain.agent import AgentSlot


class AgentFocus(Protocol):
    def focus(self, slot: int) -> AgentSlot: ...
