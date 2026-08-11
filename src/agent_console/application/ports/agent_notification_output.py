from typing import Protocol


class AgentNotificationOutput(Protocol):
    def completed(self, slot: int) -> None: ...
