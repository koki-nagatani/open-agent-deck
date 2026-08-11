import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen

from agent_console.domain.agent import AgentState


class CodexHookDecoder:
    _EVENT_STATES = {
        "SessionStart": AgentState.IDLE,
        "UserPromptSubmit": AgentState.RUNNING,
        "PreToolUse": AgentState.RUNNING,
        "PermissionRequest": AgentState.NEEDS_APPROVAL,
        "PostToolUse": AgentState.RUNNING,
        "Stop": AgentState.COMPLETED,
        "SessionEnd": AgentState.OFF,
    }

    def state_for(self, payload: Mapping[str, Any]) -> AgentState | None:
        event_name = payload.get("hook_event_name")
        if not isinstance(event_name, str):
            raise ValueError("Codex hook_event_name must be a string")
        return self._EVENT_STATES.get(event_name)


OpenUrl = Callable[..., Any]


@dataclass(frozen=True, slots=True)
class CodexHookRelay:
    slot: int
    port: int = 8765
    host: str = "127.0.0.1"
    timeout: float = 2
    opener: OpenUrl = urlopen

    def send(self, payload: Mapping[str, Any]) -> None:
        if not 1 <= self.slot <= 5:
            raise ValueError("Codex hook slot must be between 1 and 5")
        event_name = payload.get("hook_event_name")
        if not isinstance(event_name, str):
            raise ValueError("Codex hook_event_name must be a string")
        request = Request(
            f"http://{self.host}:{self.port}/hooks/codex/{self.slot}",
            data=json.dumps({"hook_event_name": event_name}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with self.opener(request, timeout=self.timeout) as response:
                if response.status in (200, 204):
                    return None
                raise ValueError(f"Codex hook receiver returned HTTP {response.status}")
        except (OSError, URLError) as error:
            raise ValueError(f"Codex hook receiver is unavailable: {error}") from error
