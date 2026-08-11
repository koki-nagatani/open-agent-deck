import json
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from agent_console.adapters.providers.bridge_control import (
    BridgeControlClient,
    configuration_identity,
)
from agent_console.adapters.providers.claude_hooks import ClaudeHookDecoder
from agent_console.adapters.providers.codex_hooks import CodexHookDecoder
from agent_console.adapters.providers.provider_hooks import ProviderHookServer
from agent_console.domain.agent import AgentState


class ProviderHookServerTest(unittest.TestCase):
    def test_authenticated_health_reports_running_bridge(self) -> None:
        with self._server([], []) as server:
            self.assertTrue(BridgeControlClient(port=server.bound_port).health())

    def test_routes_selection_clear_control(self) -> None:
        calls: list[str] = []
        server = self._server([], [])
        server.selection_clearer = lambda: calls.append("clear")

        with server:
            cleared = BridgeControlClient(port=server.bound_port).clear_selection()

        self.assertTrue(cleared)
        self.assertEqual(calls, ["clear"])

    def test_routes_configuration_reload_control(self) -> None:
        calls: list[str] = []
        server = self._server([], [])
        server.configuration_reloader = lambda: calls.append("reload")
        server.configuration_identity = configuration_identity(Path("/configuration"))

        with server:
            reloaded = BridgeControlClient(port=server.bound_port).reload_configuration(
                Path("/configuration")
            )

        self.assertTrue(reloaded)
        self.assertEqual(calls, ["reload"])

    def test_rejects_reload_for_a_different_configuration(self) -> None:
        calls: list[str] = []
        server = self._server([], [])
        server.configuration_reloader = lambda: calls.append("reload")
        server.configuration_identity = configuration_identity(Path("/configuration-a"))

        with server:
            reloaded = BridgeControlClient(port=server.bound_port).reload_configuration(
                Path("/configuration-b")
            )

        self.assertFalse(reloaded)
        self.assertEqual(calls, [])

    def test_rejects_control_without_custom_header(self) -> None:
        calls: list[str] = []
        server = self._server([], [])
        server.selection_clearer = lambda: calls.append("clear")
        with server, self.assertRaises(HTTPError) as raised:
            request = Request(
                f"http://127.0.0.1:{server.bound_port}/control/selection/clear",
                data=b"",
                method="POST",
            )
            urlopen(request, timeout=2)

        self.assertEqual(raised.exception.code, 400)
        self.assertEqual(calls, [])

    def test_routes_each_provider_to_its_state_sink(self) -> None:
        claude_states: list[tuple[int, AgentState]] = []
        codex_states: list[tuple[int, AgentState]] = []
        with self._server(claude_states, codex_states) as server:
            claude_status = self._post(
                server,
                "/hooks/claude/3",
                {"hook_event_name": "PermissionRequest"},
            )
            codex_status = self._post(
                server,
                "/hooks/codex/1",
                {"hook_event_name": "SessionStart"},
            )

        self.assertEqual((claude_status, codex_status), (204, 204))
        self.assertEqual(claude_states, [(3, AgentState.NEEDS_APPROVAL)])
        self.assertEqual(codex_states, [(1, AgentState.IDLE)])

    def test_rejects_invalid_slot_path(self) -> None:
        with (
            self._server([], []) as server,
            self.assertRaises(HTTPError) as raised,
        ):
            self._post(server, "/hooks/codex/6", {"hook_event_name": "Stop"})

        self.assertEqual(raised.exception.code, 400)

    def test_rejects_unsupported_provider(self) -> None:
        with (
            self._server([], []) as server,
            self.assertRaises(HTTPError) as raised,
        ):
            self._post(server, "/hooks/other/1", {"hook_event_name": "Stop"})

        self.assertEqual(raised.exception.code, 400)

    def test_returns_bad_request_when_state_sink_rejects_slot(self) -> None:
        def reject_slot(slot: int, state: AgentState) -> None:
            del slot, state
            raise ValueError("slot provider mismatch")

        server = ProviderHookServer(
            decoders={"codex": CodexHookDecoder()},
            state_sinks={"codex": reject_slot},
            port=0,
        )
        with server, self.assertRaises(HTTPError) as raised:
            self._post(server, "/hooks/codex/1", {"hook_event_name": "Stop"})

        self.assertEqual(raised.exception.code, 400)

    @staticmethod
    def _server(
        claude_states: list[tuple[int, AgentState]],
        codex_states: list[tuple[int, AgentState]],
    ) -> ProviderHookServer:
        return ProviderHookServer(
            decoders={
                "claude": ClaudeHookDecoder(),
                "codex": CodexHookDecoder(),
            },
            state_sinks={
                "claude": lambda slot, state: claude_states.append((slot, state)),
                "codex": lambda slot, state: codex_states.append((slot, state)),
            },
            port=0,
        )

    @staticmethod
    def _post(
        server: ProviderHookServer,
        path: str,
        payload: dict[str, object],
    ) -> int:
        request = Request(
            f"http://127.0.0.1:{server.bound_port}{path}",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=2) as response:
            return response.status


if __name__ == "__main__":
    unittest.main()
