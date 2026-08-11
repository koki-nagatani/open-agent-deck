import json
import unittest
from typing import Any

from agent_console.adapters.providers.claude_hooks import (
    ClaudeHookDecoder,
    ClaudeHookRelay,
)
from agent_console.adapters.providers.provider_hooks import ProviderHookServer
from agent_console.domain.agent import AgentState


class ClaudeHookDecoderTest(unittest.TestCase):
    def test_normalizes_lifecycle_and_permission_events(self) -> None:
        decoder = ClaudeHookDecoder()

        self.assertEqual(
            decoder.state_for({"hook_event_name": "UserPromptSubmit"}),
            AgentState.RUNNING,
        )
        self.assertEqual(
            decoder.state_for({"hook_event_name": "PreToolUse"}),
            AgentState.RUNNING,
        )
        self.assertEqual(
            decoder.state_for({"hook_event_name": "PermissionRequest"}),
            AgentState.NEEDS_APPROVAL,
        )
        self.assertEqual(
            decoder.state_for({"hook_event_name": "Stop"}),
            AgentState.COMPLETED,
        )
        self.assertEqual(
            decoder.state_for({"hook_event_name": "StopFailure"}),
            AgentState.ERROR,
        )
        self.assertEqual(
            decoder.state_for({"hook_event_name": "SessionEnd"}),
            AgentState.OFF,
        )
        self.assertIsNone(decoder.state_for({"hook_event_name": "SessionStart"}))

    def test_tool_completion_clears_approval_state(self) -> None:
        decoder = ClaudeHookDecoder()

        states = [
            decoder.state_for({"hook_event_name": "PreToolUse"}),
            decoder.state_for({"hook_event_name": "PermissionRequest"}),
            decoder.state_for({"hook_event_name": "PostToolUse"}),
        ]

        self.assertEqual(
            states,
            [
                AgentState.RUNNING,
                AgentState.NEEDS_APPROVAL,
                AgentState.RUNNING,
            ],
        )

    def test_normalizes_supported_notifications(self) -> None:
        decoder = ClaudeHookDecoder()

        self.assertEqual(
            decoder.state_for(
                {
                    "hook_event_name": "Notification",
                    "notification_type": "idle_prompt",
                }
            ),
            AgentState.NEEDS_INPUT,
        )
        self.assertIsNone(
            decoder.state_for(
                {
                    "hook_event_name": "Notification",
                    "notification_type": "auth_success",
                }
            )
        )

    def test_rejects_missing_event_name(self) -> None:
        with self.assertRaisesRegex(ValueError, "hook_event_name"):
            ClaudeHookDecoder().state_for({})


class ClaudeHookRelayTest(unittest.TestCase):
    def test_forwards_event_to_explicit_claude_slot(self) -> None:
        states: list[tuple[int, AgentState]] = []
        server = ProviderHookServer(
            decoders={"claude": ClaudeHookDecoder()},
            state_sinks={"claude": lambda slot, state: states.append((slot, state))},
            port=0,
        )
        with server:
            ClaudeHookRelay(slot=2, port=server.bound_port).send(
                {"hook_event_name": "PermissionRequest"}
            )

        self.assertEqual(states, [(2, AgentState.NEEDS_APPROVAL)])

    def test_forwards_only_event_and_notification_type(self) -> None:
        requests: list[Any] = []

        class Response:
            status = 204

            def __enter__(self) -> "Response":
                return self

            def __exit__(self, *exception: object) -> None:
                pass

        def open_request(request: Any, *, timeout: float) -> Response:
            del timeout
            requests.append(request)
            return Response()

        ClaudeHookRelay(slot=3, opener=open_request).send(
            {
                "hook_event_name": "Notification",
                "notification_type": "idle_prompt",
                "prompt": "private prompt",
            }
        )

        self.assertEqual(
            json.loads(requests[0].data),
            {
                "hook_event_name": "Notification",
                "notification_type": "idle_prompt",
            },
        )


if __name__ == "__main__":
    unittest.main()
