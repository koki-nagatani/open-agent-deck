from pathlib import Path
from typing import Protocol

from agent_console.domain.agent import AgentProvider


class AgentSessionLifecycle(Protocol):
    def validate_create(
        self, session: str, provider: AgentProvider, slot: int
    ) -> None: ...

    def exists(self, session: str) -> bool: ...

    def create(
        self,
        session: str,
        working_directory: Path,
        provider: AgentProvider,
        slot: int,
    ) -> None: ...

    def stop(self, session: str) -> None: ...

    def focus(self, session: str) -> None: ...

    def show_agent(self, session: str) -> None: ...
