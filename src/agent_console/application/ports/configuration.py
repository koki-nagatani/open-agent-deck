from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from agent_console.domain.agent import AgentProvider, AgentSlot


@dataclass(frozen=True, slots=True)
class SoundConfiguration:
    enabled: bool = True
    completed: str = "/System/Library/Sounds/Glass.aiff"


@dataclass(frozen=True, slots=True)
class RawHidConfiguration:
    enabled: bool = False
    vendor_id: int = 0x8884
    product_id: int = 0x0908
    usage_page: int = 0xFF60
    usage_id: int = 0x61
    serial_number: str | None = None


@dataclass(frozen=True, slots=True)
class TerminalConfiguration:
    application: str = "terminal"


@dataclass(frozen=True, slots=True)
class ControlLedConfiguration:
    index: int
    available_color: tuple[int, int, int] = (0, 0, 0)
    feedback_color: tuple[int, int, int] = (0, 0, 0)
    feedback_duration_ms: int = 300


@dataclass(frozen=True, slots=True)
class ControlConfiguration:
    name: str
    key: str
    action: str
    disconnected_behavior: str
    led: ControlLedConfiguration


@dataclass(frozen=True, slots=True)
class ConsoleConfiguration:
    agents: tuple[AgentSlot, ...]
    keys: Mapping[str, str]
    sound: SoundConfiguration = SoundConfiguration()
    raw_hid: RawHidConfiguration = RawHidConfiguration()
    controls: tuple[ControlConfiguration, ...] = ()
    terminal: TerminalConfiguration = TerminalConfiguration()
    default_provider: AgentProvider = AgentProvider.CODEX


class ConfigurationLoader(Protocol):
    def load(self) -> ConsoleConfiguration: ...
