from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


class AgentState(StrEnum):
    OFF = "off"
    IDLE = "idle"
    RUNNING = "running"
    NEEDS_INPUT = "needs_input"
    NEEDS_APPROVAL = "needs_approval"
    COMPLETED = "completed"
    ERROR = "error"
    INTERRUPTED = "interrupted"


class AgentProvider(StrEnum):
    CODEX = "codex"
    CLAUDE = "claude"


@dataclass(frozen=True, slots=True)
class AgentSlot:
    number: int
    provider: AgentProvider | None = None
    project_path: Path | None = None
    worktree_path: Path | None = None
    tmux_session: str | None = None
    state: AgentState = AgentState.OFF

    def __post_init__(self) -> None:
        if not 1 <= self.number <= 5:
            raise ValueError("agent slot must be between 1 and 5")
