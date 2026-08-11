from collections.abc import Callable

from agent_console.domain.agent import AgentState

ProviderStateSink = Callable[[int, AgentState], None]
