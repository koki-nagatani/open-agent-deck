import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen

from agent_console.domain.agent import AgentState


class ClaudeHookDecoder:
    _EVENT_STATES = {
        "UserPromptSubmit": AgentState.RUNNING,
        "PreToolUse": AgentState.RUNNING,
        "PostToolUse": AgentState.RUNNING,
        "PostToolUseFailure": AgentState.RUNNING,
        "PermissionRequest": AgentState.NEEDS_APPROVAL,
        "Stop": AgentState.COMPLETED,
        "StopFailure": AgentState.ERROR,
        "SessionEnd": AgentState.OFF,
    }
    _NOTIFICATION_STATES = {
        "idle_prompt": AgentState.NEEDS_INPUT,
        "permission_prompt": AgentState.NEEDS_APPROVAL,
    }

    def state_for(self, payload: Mapping[str, Any]) -> AgentState | None:
        event_name = payload.get("hook_event_name")
        if not isinstance(event_name, str):
            raise ValueError("Claude hook_event_name must be a string")
        if event_name == "Notification":
            notification_type = payload.get("notification_type")
            return (
                self._NOTIFICATION_STATES.get(notification_type)
                if isinstance(notification_type, str)
                else None
            )
        return self._EVENT_STATES.get(event_name)


OpenUrl = Callable[..., Any]


@dataclass(frozen=True, slots=True)
class ClaudeHookRelay:
    slot: int
    port: int = 8765
    host: str = "127.0.0.1"
    timeout: float = 2
    opener: OpenUrl = urlopen

    def send(self, payload: Mapping[str, Any]) -> None:
        if not 1 <= self.slot <= 5:
            raise ValueError("Claude hook slot must be between 1 and 5")
        event_name = payload.get("hook_event_name")
        if not isinstance(event_name, str):
            raise ValueError("Claude hook_event_name must be a string")
        forwarded = {"hook_event_name": event_name}
        notification_type = payload.get("notification_type")
        if isinstance(notification_type, str):
            forwarded["notification_type"] = notification_type
        request = Request(
            f"http://{self.host}:{self.port}/hooks/claude/{self.slot}",
            data=json.dumps(forwarded).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with self.opener(request, timeout=self.timeout) as response:
                if response.status in (200, 204):
                    return
                raise ValueError(
                    f"Claude hook receiver returned HTTP {response.status}"
                )
        except (OSError, URLError) as error:
            raise ValueError(f"Claude hook receiver is unavailable: {error}") from error
