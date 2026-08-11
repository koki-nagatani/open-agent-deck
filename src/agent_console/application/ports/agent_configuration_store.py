from contextlib import AbstractContextManager
from pathlib import Path
from typing import Protocol

from agent_console.domain.agent import AgentSlot


class AgentConfigurationStore(Protocol):
    @property
    def directory(self) -> Path: ...

    def replace_empty_slot(self, agent: AgentSlot) -> None: ...

    def clear_slot(self, slot: int) -> None: ...

    def locked(self) -> AbstractContextManager[None]: ...
