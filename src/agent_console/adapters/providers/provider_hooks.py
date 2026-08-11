import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Any, Protocol
from urllib.parse import urlparse

from agent_console.adapters.providers.bridge_control import (
    CONFIGURATION_HEADER,
    CONTROL_HEADER,
)
from agent_console.application.ports.provider_state_sink import ProviderStateSink

MAX_HOOK_BODY_BYTES = 1_048_576


class HookDecoder(Protocol):
    def state_for(self, payload: Mapping[str, Any]): ...


@dataclass(slots=True)
class ProviderHookServer:
    decoders: Mapping[str, HookDecoder]
    state_sinks: Mapping[str, ProviderStateSink]
    port: int = 8765
    host: str = "127.0.0.1"
    selection_clearer: Callable[[], None] | None = None
    configuration_reloader: Callable[[], None] | None = None
    configuration_identity: str | None = None
    _server: ThreadingHTTPServer | None = field(init=False, default=None)
    _thread: Thread | None = field(init=False, default=None)

    @property
    def bound_port(self) -> int:
        if self._server is None:
            raise ValueError("provider hook server is not running")
        return self._server.server_port

    def start(self) -> None:
        if self._server is not None:
            raise ValueError("provider hook server is already running")
        try:
            server = ThreadingHTTPServer((self.host, self.port), self._build_handler())
            server.daemon_threads = False
        except (OSError, OverflowError) as error:
            raise ValueError(
                f"provider hook server could not bind {self.host}:{self.port}: {error}"
            ) from error
        self._server = server
        self._thread = Thread(target=server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        server = self._server
        thread = self._thread
        if server is None:
            return
        server.shutdown()
        server.server_close()
        if thread is not None:
            thread.join(timeout=2)
        self._server = None
        self._thread = None

    def __enter__(self) -> "ProviderHookServer":
        self.start()
        return self

    def __exit__(self, *exception: object) -> None:
        self.stop()

    def _build_handler(self) -> type[BaseHTTPRequestHandler]:
        decoders = self.decoders
        state_sinks = self.state_sinks
        selection_clearer = self.selection_clearer
        configuration_reloader = self.configuration_reloader
        expected_configuration_identity = self.configuration_identity

        class HookHandler(BaseHTTPRequestHandler):
            def setup(self) -> None:
                super().setup()
                self.connection.settimeout(2)

            def do_POST(self) -> None:
                try:
                    path = urlparse(self.path).path
                    if path.startswith("/control/"):
                        if self.headers.get("Origin") is not None:
                            raise ValueError("cross-origin control is not allowed")
                        if self.headers.get(CONTROL_HEADER) != "1":
                            raise ValueError("control header is missing or invalid")
                    if path == "/control/health":
                        self.send_response(204)
                        self.end_headers()
                        return
                    if path == "/control/selection/clear":
                        if selection_clearer is None:
                            raise ValueError("selection control is unavailable")
                        selection_clearer()
                        self.send_response(204)
                        self.end_headers()
                        return
                    if path == "/control/configuration/reload":
                        if configuration_reloader is None:
                            raise ValueError("configuration reload is unavailable")
                        if (
                            expected_configuration_identity is None
                            or self.headers.get(CONFIGURATION_HEADER)
                            != expected_configuration_identity
                        ):
                            raise ValueError("configuration identity does not match")
                        configuration_reloader()
                        self.send_response(204)
                        self.end_headers()
                        return
                    provider, slot = self._target_from_path()
                    payload = self._read_payload()
                    state = decoders[provider].state_for(payload)
                    if state is not None:
                        state_sinks[provider](slot, state)
                except (KeyError, ValueError, json.JSONDecodeError) as error:
                    self.send_error(400, str(error))
                    return
                except TimeoutError:
                    self.send_error(408, "provider hook body read timed out")
                    return
                self.send_response(204)
                self.end_headers()

            def _target_from_path(self) -> tuple[str, int]:
                parts = urlparse(self.path).path.strip("/").split("/")
                if len(parts) != 3 or parts[0] != "hooks":
                    raise ValueError("expected hook path /hooks/<provider>/<slot>")
                provider = parts[1]
                if provider not in decoders or provider not in state_sinks:
                    raise ValueError(f"unsupported hook provider: {provider}")
                try:
                    slot = int(parts[2])
                except ValueError as error:
                    raise ValueError("hook slot must be an integer") from error
                if not 1 <= slot <= 5:
                    raise ValueError("hook slot must be between 1 and 5")
                return provider, slot

            def _read_payload(self) -> dict[str, Any]:
                raw_length = self.headers.get("Content-Length")
                try:
                    length = int(raw_length) if raw_length is not None else -1
                except ValueError as error:
                    raise ValueError("invalid Content-Length") from error
                if not 0 <= length <= MAX_HOOK_BODY_BYTES:
                    raise ValueError("provider hook body has an invalid size")
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise ValueError("provider hook body must be a JSON object")
                return payload

            def log_message(self, format: str, *arguments: object) -> None:
                del format, arguments

        return HookHandler
