from pathlib import Path
from typing import Protocol

from agent_console.domain.agent import AgentProvider


class ProviderHookSetup(Protocol):
    def is_configured(self, provider: AgentProvider) -> bool: ...

    def install(self, provider: AgentProvider) -> Path: ...
