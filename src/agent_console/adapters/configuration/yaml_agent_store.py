import os
import tempfile
from contextlib import contextmanager
from fcntl import LOCK_EX, LOCK_UN, flock
from pathlib import Path
from typing import Any

import yaml
from yaml.nodes import MappingNode, ScalarNode

from agent_console.domain.agent import AgentSlot


class YamlAgentConfigurationStore:
    def __init__(self, directory: Path) -> None:
        self._directory = directory

    @property
    def directory(self) -> Path:
        return self._directory

    def replace_empty_slot(self, agent: AgentSlot) -> None:
        path = self._directory / "agents.yaml"
        try:
            original = path.read_text(encoding="utf-8")
            document = yaml.safe_load(original)
        except FileNotFoundError as error:
            raise ValueError(f"configuration file not found: {path}") from error
        except yaml.YAMLError as error:
            raise ValueError(f"invalid YAML in {path}: {error}") from error
        if not isinstance(document, dict) or not isinstance(
            document.get("agents"), dict
        ):
            raise ValueError(f"agents configuration must be a mapping: {path}")
        agents: dict[Any, Any] = document["agents"]
        current = agents.get(agent.number)
        if not isinstance(current, dict):
            raise ValueError(f"agent slot {agent.number} must be a mapping")
        if current.get("provider") is not None:
            raise ValueError(f"agent slot {agent.number} became occupied")

        replacement: dict[str, object] = {
            "provider": agent.provider.value if agent.provider else None,
            "project_path": str(agent.project_path) if agent.project_path else None,
            "tmux_session": agent.tmux_session,
        }
        if agent.worktree_path is not None:
            replacement["worktree_path"] = str(agent.worktree_path)
        content = self._replace_slot_value(original, agent.number, replacement)
        self._atomic_write(path, content)

    def clear_slot(self, slot: int) -> None:
        path = self._directory / "agents.yaml"
        try:
            original = path.read_text(encoding="utf-8")
            document = yaml.safe_load(original)
        except FileNotFoundError as error:
            raise ValueError(f"configuration file not found: {path}") from error
        except yaml.YAMLError as error:
            raise ValueError(f"invalid YAML in {path}: {error}") from error
        if not isinstance(document, dict) or not isinstance(
            document.get("agents"), dict
        ):
            raise ValueError(f"agents configuration must be a mapping: {path}")
        agents: dict[Any, Any] = document["agents"]
        current = agents.get(slot)
        if not isinstance(current, dict):
            raise ValueError(f"agent slot {slot} must be a mapping")
        if current.get("provider") is None:
            raise ValueError(f"agent slot {slot} is already empty")
        content = self._replace_slot_value(
            original,
            slot,
            {"provider": None, "project_path": None, "tmux_session": None},
        )
        self._atomic_write(path, content)

    @staticmethod
    def _replace_slot_value(
        original: str,
        slot: int,
        replacement: dict[str, object],
    ) -> str:
        root = yaml.compose(original)
        if not isinstance(root, MappingNode):
            raise ValueError("agents configuration must be a mapping")
        agents_node = next(
            (
                value
                for key, value in root.value
                if isinstance(key, ScalarNode) and key.value == "agents"
            ),
            None,
        )
        if not isinstance(agents_node, MappingNode):
            raise ValueError("agents must be a mapping")
        slot_pair_index = next(
            (
                index
                for index, (key, _value) in enumerate(agents_node.value)
                if isinstance(key, ScalarNode) and key.value == str(slot)
            ),
            None,
        )
        if slot_pair_index is None:
            raise ValueError(f"agent slot {slot} is missing")
        key_node, _value_node = agents_node.value[slot_pair_index]
        start = key_node.start_mark.index - key_node.start_mark.column
        end = YamlAgentConfigurationStore._entry_end(
            original,
            key_node.start_mark.line,
            key_node.start_mark.column,
        )
        rendered = yaml.safe_dump(
            {slot: replacement},
            default_flow_style=False,
            sort_keys=False,
            allow_unicode=True,
            width=10_000,
        )
        indentation = " " * key_node.start_mark.column
        indented = "".join(
            f"{indentation}{line}" if line.strip() else line
            for line in rendered.splitlines(keepends=True)
        )
        updated = original[:start] + indented + original[end:]
        try:
            yaml.safe_load(updated)
        except yaml.YAMLError as error:
            raise ValueError("generated agents configuration is invalid") from error
        return updated

    @staticmethod
    def _entry_end(original: str, key_line: int, key_column: int) -> int:
        lines = original.splitlines(keepends=True)
        offsets: list[int] = []
        offset = 0
        for line in lines:
            offsets.append(offset)
            offset += len(line)
        for line_number in range(key_line + 1, len(lines)):
            line = lines[line_number]
            stripped = line.lstrip(" ")
            indentation = len(line) - len(stripped)
            if not stripped.strip():
                next_content = next(
                    (
                        candidate
                        for candidate in lines[line_number + 1 :]
                        if candidate.strip()
                    ),
                    None,
                )
                if next_content is None:
                    return offsets[line_number]
                next_stripped = next_content.lstrip(" ")
                next_indentation = len(next_content) - len(next_stripped)
                if next_indentation <= key_column:
                    return offsets[line_number]
                continue
            if stripped.startswith("#") and indentation <= key_column:
                return offsets[line_number]
            if not stripped.startswith("#") and indentation <= key_column:
                return offsets[line_number]
        return len(original)

    @contextmanager
    def locked(self):
        self._directory.mkdir(parents=True, exist_ok=True)
        lock_path = self._directory / ".agents.lock"
        with lock_path.open("a", encoding="utf-8") as stream:
            flock(stream.fileno(), LOCK_EX)
            try:
                yield
            finally:
                flock(stream.fileno(), LOCK_UN)

    @staticmethod
    def _atomic_write(path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{path.name}.",
            dir=path.parent,
            text=True,
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if temporary.exists():
                temporary.unlink()
