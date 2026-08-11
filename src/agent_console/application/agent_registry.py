from collections.abc import Iterable
from dataclasses import dataclass, field, replace

from agent_console.domain.agent import AgentSlot, AgentState


@dataclass(slots=True)
class AgentRegistry:
    _slots: dict[int, AgentSlot] = field(default_factory=dict)
    selected_agent: int | None = None

    @classmethod
    def from_slots(cls, slots: Iterable[AgentSlot]) -> "AgentRegistry":
        registry = cls()
        for slot in slots:
            if slot.number in registry._slots:
                raise ValueError(f"duplicate agent slot: {slot.number}")
            registry._slots[slot.number] = slot
        return registry

    def get(self, number: int) -> AgentSlot:
        try:
            return self._slots[number]
        except KeyError as error:
            raise ValueError(f"agent slot is not configured: {number}") from error

    def slots(self) -> tuple[AgentSlot, ...]:
        return tuple(self._slots[number] for number in sorted(self._slots))

    def select(self, number: int) -> AgentSlot:
        slot = self.get(number)
        self.selected_agent = number
        return slot

    def clear_selection(self) -> None:
        self.selected_agent = None

    def set_state(self, number: int, state: AgentState) -> AgentSlot:
        slot = replace(self.get(number), state=state)
        self._slots[number] = slot
        return slot
