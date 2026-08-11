from typing import Protocol

from agent_console.application.event_router import ConsoleEvent


class EventDecoder(Protocol):
    def event_for_key(self, key: str) -> ConsoleEvent: ...
