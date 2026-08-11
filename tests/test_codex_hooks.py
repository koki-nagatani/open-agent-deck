import json
import unittest
from io import BytesIO
from typing import Any

from agent_console.adapters.providers.codex_hooks import (
    CodexHookDecoder,
    CodexHookRelay,
)
from agent_console.adapters.providers.provider_hooks import ProviderHookServer
from agent_console.domain.agent import AgentState


class CodexHookDecoderTest(unittest.TestCase):
    def test_normalizes_supported_lifecycle_events(self) -> None:
        decoder = CodexHookDecoder()
        expected = {
            "SessionStart": AgentState.IDLE,
            "UserPromptSubmit": AgentState.RUNNING,
            "PreToolUse": AgentState.RUNNING,
            "PermissionRequest": AgentState.NEEDS_APPROVAL,
            "PostToolUse": AgentState.RUNNING,
            "Stop": AgentState.COMPLETED,
            "SessionEnd": AgentState.OFF,
        }

        for event_name, state in expected.items():
            with self.subTest(event_name=event_name):
                self.assertEqual(
                    decoder.state_for({"hook_event_name": event_name}), state
                )

    def test_ignores_unknown_event(self) -> None:
        self.assertIsNone(
            CodexHookDecoder().state_for({"hook_event_name": "PreCompact"})
        )

    def test_rejects_missing_event_name(self) -> None:
        with self.assertRaisesRegex(ValueError, "hook_event_name"):
            CodexHookDecoder().state_for({})


class CodexHookRelayTest(unittest.TestCase):
    def test_forwards_event_to_explicit_codex_slot(self) -> None:
        states: list[tuple[int, AgentState]] = []
        server = ProviderHookServer(
            decoders={"codex": CodexHookDecoder()},
            state_sinks={"codex": lambda slot, state: states.append((slot, state))},
            port=0,
        )
        with server:
            CodexHookRelay(slot=1, port=server.bound_port).send(
                {"hook_event_name": "PermissionRequest"}
            )

        self.assertEqual(states, [(1, AgentState.NEEDS_APPROVAL)])

    def test_rejects_invalid_slot_without_sending(self) -> None:
        with self.assertRaisesRegex(ValueError, "between 1 and 5"):
            CodexHookRelay(slot=6).send({"hook_event_name": "Stop"})

    def test_forwards_only_the_event_name(self) -> None:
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

        CodexHookRelay(slot=1, opener=open_request).send(
            {
                "hook_event_name": "PreToolUse",
                "prompt": "private prompt",
                "tool_input": {"command": "private command"},
            }
        )

        self.assertEqual(
            json.loads(requests[0].data),
            {"hook_event_name": "PreToolUse"},
        )

    def test_discards_legacy_structured_approval_decision(self) -> None:
        decision = {
            "hookSpecificOutput": {
                "hookEventName": "PermissionRequest",
                "decision": {"behavior": "deny"},
            }
        }

        class Response(BytesIO):
            status = 200

            def __enter__(self) -> "Response":
                return self

            def __exit__(self, *exception: object) -> None:
                pass

        result = CodexHookRelay(
            slot=1,
            opener=lambda request, timeout: Response(json.dumps(decision).encode()),
        ).send({"hook_event_name": "PermissionRequest"})

        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
