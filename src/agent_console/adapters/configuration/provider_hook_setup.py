import fcntl
import json
import os
import shlex
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from agent_console.domain.agent import AgentProvider

_EVENTS = {
    AgentProvider.CODEX: (
        "SessionStart",
        "UserPromptSubmit",
        "PreToolUse",
        "PermissionRequest",
        "PostToolUse",
        "Stop",
        "SessionEnd",
    ),
    AgentProvider.CLAUDE: (
        "UserPromptSubmit",
        "PreToolUse",
        "PostToolUse",
        "PostToolUseFailure",
        "PermissionRequest",
        "Notification",
        "Stop",
        "StopFailure",
        "SessionEnd",
    ),
}


@dataclass(slots=True)
class JsonProviderHookSetup:
    home: Path = field(default_factory=Path.home)
    port: int = 8765

    def is_configured(self, provider: AgentProvider) -> bool:
        document = self._load(self._path(provider), missing_ok=True)
        expected = self._command(provider)
        for event in _EVENTS[provider]:
            deck_handlers = [
                handler
                for handler in self._handlers(document, event)
                if self._is_deck_handler(handler, provider)
            ]
            if len(deck_handlers) != 1 or deck_handlers[0].get("command") != expected:
                return False
        return True

    def install(self, provider: AgentProvider) -> Path:
        path = self._path(provider)
        if path.is_symlink():
            raise ValueError(
                f"provider hook configuration must not be a symlink: {path}"
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._locked(path):
            self._install_locked(path, provider)
        return path

    def _install_locked(self, path: Path, provider: AgentProvider) -> None:
        document = self._load(path, missing_ok=True)
        hooks = document.setdefault("hooks", {})
        if not isinstance(hooks, dict):
            raise ValueError(f"provider hooks must be a JSON object: {path}")
        command = self._command(provider)
        for event in _EVENTS[provider]:
            groups = hooks.setdefault(event, [])
            if not isinstance(groups, list):
                raise ValueError(f"provider hook event must be a JSON array: {event}")
            retained: list[Any] = []
            for group in groups:
                if not isinstance(group, dict):
                    retained.append(group)
                    continue
                handlers = group.get("hooks")
                if not isinstance(handlers, list):
                    retained.append(group)
                    continue
                unrelated = [
                    handler
                    for handler in handlers
                    if not self._is_deck_handler(handler, provider)
                ]
                if unrelated:
                    updated = dict(group)
                    updated["hooks"] = unrelated
                    retained.append(updated)
            retained.append(
                {
                    "hooks": [
                        {
                            "type": "command",
                            "command": command,
                            "timeout": 3,
                        }
                    ]
                }
            )
            hooks[event] = retained
        self._write_with_backup(path, document)

    def _path(self, provider: AgentProvider) -> Path:
        return (
            self.home / ".codex/hooks.json"
            if provider is AgentProvider.CODEX
            else self.home / ".claude/settings.json"
        )

    def _command(self, provider: AgentProvider) -> str:
        return f"agent-console {provider.value} hook --port {self.port}"

    @staticmethod
    def _load(path: Path, *, missing_ok: bool) -> dict[str, Any]:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            if missing_ok:
                return {}
            raise
        except json.JSONDecodeError as error:
            raise ValueError(f"provider hook JSON is invalid: {path}") from error
        if not isinstance(value, dict):
            raise ValueError(f"provider hook configuration must be an object: {path}")
        return value

    @staticmethod
    def _handlers(document: dict[str, Any], event: str) -> list[Any]:
        hooks = document.get("hooks")
        if not isinstance(hooks, dict):
            return []
        groups = hooks.get(event)
        if not isinstance(groups, list):
            return []
        result: list[Any] = []
        for group in groups:
            if isinstance(group, dict) and isinstance(group.get("hooks"), list):
                result.extend(group["hooks"])
        return result

    @staticmethod
    def _is_deck_handler(handler: Any, provider: AgentProvider) -> bool:
        if not isinstance(handler, dict):
            return False
        command = handler.get("command")
        if handler.get("type") == "command" and isinstance(command, str):
            return JsonProviderHookSetup._is_valid_deck_command(command, provider)
        url = handler.get("url")
        return (
            provider is AgentProvider.CLAUDE
            and handler.get("type") == "http"
            and isinstance(url, str)
            and JsonProviderHookSetup._is_valid_claude_url(url)
        )

    @staticmethod
    def _is_valid_deck_command(command: str, provider: AgentProvider) -> bool:
        try:
            tokens = shlex.split(command)
        except ValueError:
            return False
        if (
            len(tokens) < 3
            or Path(tokens[0]).name != "agent-console"
            or tokens[1:3] != [provider.value, "hook"]
        ):
            return False
        index = 3
        seen: set[str] = set()
        while index < len(tokens):
            token = tokens[index]
            if token in {"--slot", "--port"}:
                option = token
                if option in seen or index + 1 >= len(tokens):
                    return False
                raw_value = tokens[index + 1]
                seen.add(option)
                index += 2
            elif token.startswith("--slot=") or token.startswith("--port="):
                option, raw_value = token.split("=", 1)
                if option in seen:
                    return False
                seen.add(option)
                index += 1
            else:
                return False
            try:
                number = int(raw_value)
            except ValueError:
                return False
            if option == "--slot":
                if not 1 <= number <= 5:
                    return False
            elif not 1 <= number <= 65535:
                return False
        return True

    @staticmethod
    def _is_valid_claude_url(value: str) -> bool:
        parsed = urlparse(value)
        if parsed.scheme != "http" or parsed.hostname not in {
            "127.0.0.1",
            "localhost",
        }:
            return False
        try:
            if parsed.port is None or not 1 <= parsed.port <= 65535:
                return False
        except ValueError:
            return False
        prefix = "/hooks/claude/"
        if not parsed.path.startswith(prefix):
            return False
        try:
            slot = int(parsed.path.removeprefix(prefix))
        except ValueError:
            return False
        return 1 <= slot <= 5

    @staticmethod
    @contextmanager
    def _locked(path: Path) -> Iterator[None]:
        lock_path = path.with_name(f".{path.name}.open-agent-deck.lock")
        with lock_path.open("a+", encoding="utf-8") as stream:
            os.chmod(lock_path, 0o600)
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

    @staticmethod
    def _write_with_backup(path: Path, document: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        backup = path.with_name(f"{path.name}.before-open-agent-deck")
        if path.exists() and not backup.exists():
            backup.write_bytes(path.read_bytes())
            os.chmod(backup, 0o600)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(document, stream, indent=2, ensure_ascii=False)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temporary, 0o600)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
