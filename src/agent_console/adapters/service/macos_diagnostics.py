import json
import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib import import_module
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from agent_console.adapters.configuration.yaml_loader import YamlConfigurationLoader
from agent_console.adapters.device.raw_hid_transport import HidApiBackend
from agent_console.adapters.providers.bridge_control import BridgeControlClient
from agent_console.adapters.service.launchd import LaunchdServiceAdapter
from agent_console.application.diagnostics import DiagnosticCheck, DiagnosticStatus
from agent_console.domain.agent import AgentProvider


@dataclass(slots=True)
class MacOSDiagnosticProbe:
    home: Path = field(default_factory=Path.home)
    platform: str = sys.platform
    executable_finder: Callable[[str], str | None] = shutil.which
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
    module_importer: Callable[[str], Any] = import_module
    hid_backend_factory: Callable[[], Any] = HidApiBackend
    environment: Mapping[str, str] = field(default_factory=lambda: os.environ)
    bridge_health_checker: Callable[[], bool] = field(
        default_factory=lambda: BridgeControlClient(timeout_seconds=0.2).health
    )

    def inspect(
        self,
        configuration_directory: Path,
        executable: Path,
    ) -> tuple[DiagnosticCheck, ...]:
        checks: list[DiagnosticCheck] = []
        checks.append(self._platform_check())
        checks.append(self._installation_check(executable))

        try:
            configuration = YamlConfigurationLoader(configuration_directory).load()
            checks.append(
                DiagnosticCheck(
                    "configuration",
                    DiagnosticStatus.PASS,
                    str(configuration_directory),
                )
            )
        except ValueError:
            checks.append(
                DiagnosticCheck(
                    "configuration",
                    DiagnosticStatus.FAIL,
                    f"configuration could not be loaded or validated: "
                    f"{configuration_directory}",
                    "run: agent-console config init",
                )
            )
            return tuple(checks)

        checks.append(self._accessibility_check())
        checks.append(self._executable_check("tmux", required=True))
        configured_providers = {
            slot.provider for slot in configuration.agents if slot.provider is not None
        }
        for provider in AgentProvider:
            checks.append(
                self._executable_check(
                    provider.value,
                    required=provider in configured_providers,
                )
            )
        if configuration.terminal.application == "wezterm":
            checks.append(self._executable_check("wezterm", required=True))
        else:
            checks.append(self._terminal_app_check())
        checks.append(self._service_check(executable))
        checks.append(self._device_check(configuration))
        checks.extend(self._hook_checks(configuration.agents))
        return tuple(checks)

    def _platform_check(self) -> DiagnosticCheck:
        if self.platform == "darwin":
            return DiagnosticCheck("platform", DiagnosticStatus.PASS, "macOS")
        return DiagnosticCheck(
            "platform",
            DiagnosticStatus.FAIL,
            f"unsupported platform: {self.platform}",
            "run Open Agent Deck on macOS",
        )

    @staticmethod
    def _installation_check(executable: Path) -> DiagnosticCheck:
        resolved = executable.expanduser().resolve()
        if "/dist/" in str(resolved):
            return DiagnosticCheck(
                "installation",
                DiagnosticStatus.WARN,
                f"development artifact: {resolved}",
                "run: ./scripts/install-macos-binary.sh",
            )
        return DiagnosticCheck("installation", DiagnosticStatus.PASS, str(resolved))

    def _accessibility_check(self) -> DiagnosticCheck:
        if self.bridge_health_checker():
            return DiagnosticCheck(
                "accessibility",
                DiagnosticStatus.PASS,
                "background Bridge keyboard monitoring is active",
            )
        try:
            quartz = self.module_importer("Quartz")
            trusted = bool(quartz.CGPreflightListenEventAccess())
        except (ImportError, AttributeError) as error:
            return DiagnosticCheck(
                "accessibility",
                DiagnosticStatus.FAIL,
                f"Quartz check unavailable: {error}",
                "install the macos extra or use the standalone binary",
            )
        if trusted:
            return DiagnosticCheck(
                "accessibility", DiagnosticStatus.PASS, "keyboard access granted"
            )
        return DiagnosticCheck(
            "accessibility",
            DiagnosticStatus.FAIL,
            "keyboard access is not granted",
            "enable agent-console in System Settings > Privacy & Security > Accessibility",
        )

    def _executable_check(self, name: str, *, required: bool) -> DiagnosticCheck:
        path = self.executable_finder(name)
        if path is None:
            return DiagnosticCheck(
                name,
                DiagnosticStatus.FAIL if required else DiagnosticStatus.WARN,
                "executable not found",
                f"install {name} or remove its configured Agent slots",
            )
        try:
            version_arguments = ["-V"] if name == "tmux" else ["--version"]
            result = self.runner(
                [path, *version_arguments],
                check=False,
                capture_output=True,
                text=True,
                timeout=3,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            return DiagnosticCheck(
                name,
                DiagnosticStatus.FAIL if required else DiagnosticStatus.WARN,
                f"version check failed: {error}",
            )
        version = (result.stdout or result.stderr).strip().splitlines()
        detail = version[0] if version else path
        status = (
            DiagnosticStatus.PASS
            if result.returncode == 0
            else DiagnosticStatus.FAIL
            if required
            else DiagnosticStatus.WARN
        )
        return DiagnosticCheck(name, status, detail)

    def _terminal_app_check(self) -> DiagnosticCheck:
        path = Path("/System/Applications/Utilities/Terminal.app")
        if path.exists():
            return DiagnosticCheck("terminal", DiagnosticStatus.PASS, str(path))
        return DiagnosticCheck(
            "terminal",
            DiagnosticStatus.FAIL,
            "macOS Terminal.app was not found",
        )

    def _service_check(self, executable: Path) -> DiagnosticCheck:
        service = LaunchdServiceAdapter(
            executable,
            home=self.home,
            environment=self.environment,
            runner=self.runner,
        )
        if not service.plist_path.is_file():
            return DiagnosticCheck(
                "service",
                DiagnosticStatus.WARN,
                "launchd service is not installed",
                "run: agent-console service install",
            )
        try:
            result = self.runner(
                ["launchctl", "print", service.service_target],
                check=False,
                capture_output=True,
                text=True,
                timeout=3,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            return DiagnosticCheck(
                "service", DiagnosticStatus.FAIL, f"status check failed: {error}"
            )
        if result.returncode == 0:
            states = [
                line.split("=", 1)[1].strip()
                for line in result.stdout.splitlines()
                if line.strip().startswith("state =")
            ]
            if not states:
                return DiagnosticCheck(
                    "service",
                    DiagnosticStatus.FAIL,
                    "status check failed: launchd output has no job state",
                )
            if states[0] == "running":
                return DiagnosticCheck("service", DiagnosticStatus.PASS, "running")
            return DiagnosticCheck(
                "service",
                DiagnosticStatus.FAIL,
                "installed but stopped",
                "run: agent-console service start",
            )
        detail = (result.stderr or result.stdout).strip()
        if result.returncode != 113 or "Could not find service" not in detail:
            return DiagnosticCheck(
                "service",
                DiagnosticStatus.FAIL,
                f"status check failed: {detail or 'unknown launchctl error'}",
            )
        return DiagnosticCheck(
            "service",
            DiagnosticStatus.FAIL,
            "installed but stopped",
            "run: agent-console service start",
        )

    def _device_check(self, configuration: Any) -> DiagnosticCheck:
        raw_hid = configuration.raw_hid
        if not raw_hid.enabled:
            return DiagnosticCheck(
                "raw-hid",
                DiagnosticStatus.WARN,
                "disabled in configuration",
            )
        try:
            descriptors = self.hid_backend_factory().enumerate(
                raw_hid.vendor_id,
                raw_hid.product_id,
            )
        except Exception as error:
            return DiagnosticCheck(
                "raw-hid",
                DiagnosticStatus.FAIL,
                f"device enumeration failed: {error}",
            )
        matches = [
            item
            for item in descriptors
            if item.get("usage_page") == raw_hid.usage_page
            and item.get("usage") == raw_hid.usage_id
            and (
                raw_hid.serial_number is None
                or item.get("serial_number") == raw_hid.serial_number
            )
        ]
        if matches:
            return DiagnosticCheck(
                "raw-hid", DiagnosticStatus.PASS, "Handyman Raw HID interface found"
            )
        return DiagnosticCheck(
            "raw-hid",
            DiagnosticStatus.FAIL,
            "configured Raw HID interface was not found",
            "connect Handyman or verify device.raw_hid identifiers",
        )

    def _hook_checks(self, slots: Sequence[Any]) -> list[DiagnosticCheck]:
        checks: list[DiagnosticCheck] = []
        documents = {
            AgentProvider.CODEX: self._json_document(self.home / ".codex/hooks.json"),
            AgentProvider.CLAUDE: self._json_document(
                self.home / ".claude/settings.json"
            ),
        }
        codex_path, codex_document = documents[AgentProvider.CODEX]
        if codex_document is not None:
            codex_strings = tuple(self._codex_hook_commands(codex_document))
            relay_routes = {
                route
                for value in codex_strings
                if (route := self._codex_relay_route(value)) is not None
            }
            invalid = ("invalid", None) in relay_routes
            valid_routes = relay_routes - {("invalid", None)}
            dynamic = ("dynamic", None) in valid_routes
            explicit_slots = {slot for kind, slot in valid_routes if kind == "slot"}
            if invalid or (dynamic and explicit_slots) or len(explicit_slots) > 1:
                checks.append(
                    DiagnosticCheck(
                        "codex-hook-conflicts",
                        DiagnosticStatus.FAIL,
                        f"conflicting or invalid Deck relay commands in {codex_path}",
                        "replace all legacy per-slot Deck hooks with one dynamic "
                        "command and review every source in Codex /hooks",
                    )
                )
            else:
                checks.append(
                    DiagnosticCheck(
                        "codex-hook-sources",
                        DiagnosticStatus.WARN,
                        "other Codex config layers and plugins are not inspected",
                        "open Codex /hooks and confirm only the intended dynamic "
                        "Open Agent Deck relay is enabled",
                    )
                )
        claude_path, claude_document = documents[AgentProvider.CLAUDE]
        if claude_document is not None:
            claude_values = tuple(
                self._provider_hook_values(claude_document, AgentProvider.CLAUDE)
            )
            command_routes = {
                route
                for value in claude_values
                if (route := self._claude_relay_route(value)) is not None
            }
            dynamic = ("dynamic", None) in command_routes
            explicit_slots = {slot for kind, slot in command_routes if kind == "slot"}
            legacy_slots = {
                slot
                for value in claude_values
                if (slot := self._claude_http_slot(value)) is not None
            }
            invalid_http = any(
                urlparse(value).path.startswith("/hooks/claude/")
                and self._claude_http_slot(value) is None
                for value in claude_values
            )
            if (
                ("invalid", None) in command_routes
                or invalid_http
                or (dynamic and (explicit_slots or legacy_slots))
                or (explicit_slots and legacy_slots)
                or len(explicit_slots) > 1
                or len(legacy_slots) > 1
            ):
                checks.append(
                    DiagnosticCheck(
                        "claude-hook-conflicts",
                        DiagnosticStatus.FAIL,
                        f"conflicting or invalid Deck relay commands in {claude_path}",
                        "replace fixed-slot Deck HTTP hooks with one dynamic command",
                    )
                )
            else:
                checks.append(
                    DiagnosticCheck(
                        "claude-hook-sources",
                        DiagnosticStatus.WARN,
                        "other Claude Code config layers and plugins are not inspected",
                        "open Claude Code /hooks and confirm only the intended dynamic "
                        "Open Agent Deck relay is enabled",
                    )
                )
        for slot in slots:
            if slot.provider is None:
                continue
            path, document = documents[slot.provider]
            if document is None:
                checks.append(
                    DiagnosticCheck(
                        f"{slot.provider.value}-hook-{slot.number}",
                        DiagnosticStatus.FAIL,
                        f"hook configuration is missing or invalid: {path}",
                        "merge the provider hook example from README",
                    )
                )
                continue
            strings = tuple(self._provider_hook_values(document, slot.provider))
            if self._has_hook(slot.provider, slot.number, strings):
                checks.append(
                    DiagnosticCheck(
                        f"{slot.provider.value}-hook-{slot.number}",
                        DiagnosticStatus.PASS,
                        str(path),
                    )
                )
            else:
                checks.append(
                    DiagnosticCheck(
                        f"{slot.provider.value}-hook-{slot.number}",
                        DiagnosticStatus.FAIL,
                        f"slot {slot.number} hook was not found in {path}",
                        "merge the provider hook example from README",
                    )
                )
        return checks

    @staticmethod
    def _has_hook(
        provider: AgentProvider,
        slot: int,
        strings: Sequence[str],
    ) -> bool:
        if provider is AgentProvider.CLAUDE:
            expected_path = f"/hooks/claude/{slot}"
            return any(
                MacOSDiagnosticProbe._claude_relay_route(value) == ("dynamic", None)
                or MacOSDiagnosticProbe._claude_relay_route(value) == ("slot", slot)
                or (
                    MacOSDiagnosticProbe._claude_http_slot(value) == slot
                    and urlparse(value).path == expected_path
                )
                for value in strings
            )
        for value in strings:
            route = MacOSDiagnosticProbe._codex_relay_route(value)
            if route == ("dynamic", None) or route == ("slot", slot):
                return True
        return False

    @staticmethod
    def _codex_relay_route(value: str) -> tuple[str, int | None] | None:
        return MacOSDiagnosticProbe._command_relay_route(value, "codex")

    @staticmethod
    def _claude_relay_route(value: str) -> tuple[str, int | None] | None:
        return MacOSDiagnosticProbe._command_relay_route(value, "claude")

    @staticmethod
    def _claude_http_slot(value: str) -> int | None:
        parsed = urlparse(value)
        if parsed.scheme != "http" or parsed.hostname not in {
            "127.0.0.1",
            "localhost",
        }:
            return None
        try:
            if parsed.port is None or not 1 <= parsed.port <= 65535:
                return None
        except ValueError:
            return None
        prefix = "/hooks/claude/"
        if not parsed.path.startswith(prefix):
            return None
        raw_slot = parsed.path.removeprefix(prefix)
        try:
            slot = int(raw_slot)
        except ValueError:
            return None
        return slot if 1 <= slot <= 5 else None

    @staticmethod
    def _command_relay_route(
        value: str, provider: str
    ) -> tuple[str, int | None] | None:
        try:
            tokens = shlex.split(value)
        except ValueError:
            return None
        if (
            len(tokens) < 3
            or Path(tokens[0]).name != "agent-console"
            or tokens[1:3] != [provider, "hook"]
        ):
            return None
        slot: int | None = None
        port_seen = False
        index = 3
        while index < len(tokens):
            token = tokens[index]
            if token in {"--slot", "--port"}:
                if index + 1 >= len(tokens):
                    return "invalid", None
                raw_value = tokens[index + 1]
                index += 2
            elif token.startswith("--slot="):
                raw_value = token.removeprefix("--slot=")
                token = "--slot"
                index += 1
            elif token.startswith("--port="):
                raw_value = token.removeprefix("--port=")
                token = "--port"
                index += 1
            else:
                return "invalid", None
            try:
                number = int(raw_value)
            except ValueError:
                return "invalid", None
            if token == "--slot":
                if slot is not None or not 1 <= number <= 5:
                    return "invalid", None
                slot = number
            else:
                if port_seen or not 1 <= number <= 65535:
                    return "invalid", None
                port_seen = True
        return ("slot", slot) if slot is not None else ("dynamic", None)

    @staticmethod
    def _codex_hook_commands(document: Any) -> Iterable[str]:
        yield from MacOSDiagnosticProbe._provider_hook_values(
            document, AgentProvider.CODEX
        )

    @staticmethod
    def _provider_hook_values(document: Any, provider: AgentProvider) -> Iterable[str]:
        if not isinstance(document, dict):
            return
        hooks = document.get("hooks")
        if not isinstance(hooks, dict):
            return

        def handlers(value: Any) -> Iterable[str]:
            if isinstance(value, dict):
                if value.get("type") == "command" and isinstance(
                    value.get("command"), str
                ):
                    yield value["command"]
                if (
                    provider is AgentProvider.CLAUDE
                    and value.get("type") == "http"
                    and isinstance(value.get("url"), str)
                ):
                    yield value["url"]
                for child in value.values():
                    yield from handlers(child)
            elif isinstance(value, list):
                for child in value:
                    yield from handlers(child)

        yield from handlers(hooks)

    @staticmethod
    def _json_document(path: Path) -> tuple[Path, Any | None]:
        try:
            return path, json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return path, None

    @staticmethod
    def _strings(value: Any):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for key, item in value.items():
                yield from MacOSDiagnosticProbe._strings(key)
                yield from MacOSDiagnosticProbe._strings(item)
        elif isinstance(value, list):
            for item in value:
                yield from MacOSDiagnosticProbe._strings(item)
