from pathlib import Path
from typing import Any

import yaml

from agent_console.adapters.input.keymap import event_for_action
from agent_console.application.ports.configuration import (
    ConsoleConfiguration,
    ControlConfiguration,
    ControlLedConfiguration,
    RawHidConfiguration,
    SoundConfiguration,
    TerminalConfiguration,
)
from agent_console.domain.agent import AgentProvider, AgentSlot


class YamlConfigurationLoader:
    def __init__(self, config_directory: Path) -> None:
        self._config_directory = config_directory

    def load(self) -> ConsoleConfiguration:
        agents_document = self._read_mapping("agents.yaml")
        keymap_document = self._read_mapping("keymap.yaml")
        setup_document = self._read_optional_mapping("setup.yaml")
        agents = self._parse_agents(agents_document.get("agents"))
        controls = self._parse_controls(keymap_document.get("controls", {}))
        keys = self._parse_keys(keymap_document.get("keys"))
        normalized_keys = {key.upper() for key in keys}
        for control in controls:
            if control.key in normalized_keys:
                raise ValueError(
                    f"control key is also configured in keys: {control.key}"
                )
            keys[control.key] = control.action
        sound = self._parse_sound(agents_document.get("notifications", {}))
        raw_hid = self._parse_raw_hid(
            self._merged_device_configuration(agents_document, setup_document)
        )
        terminal = self._parse_terminal(
            setup_document.get("terminal", agents_document.get("terminal", {}))
        )
        default_provider = self._parse_default_provider(setup_document.get("agent", {}))
        return ConsoleConfiguration(
            agents=agents,
            keys=keys,
            sound=sound,
            raw_hid=raw_hid,
            controls=controls,
            terminal=terminal,
            default_provider=default_provider,
        )

    @staticmethod
    def _parse_default_provider(value: Any) -> AgentProvider:
        if not isinstance(value, dict):
            raise ValueError("agent setup preferences must be a mapping")
        provider = value.get("default_provider", AgentProvider.CODEX.value)
        try:
            return AgentProvider(provider)
        except (TypeError, ValueError) as error:
            raise ValueError(
                "agent.default_provider must be codex or claude"
            ) from error

    @staticmethod
    def _merged_device_configuration(
        agents_document: dict[str, Any],
        setup_document: dict[str, Any],
    ) -> Any:
        base = agents_document.get("device", {})
        if "device" not in setup_document:
            return base
        override = setup_document["device"]
        if not isinstance(base, dict) or not isinstance(override, dict):
            return override
        merged = dict(base)
        base_raw_hid = base.get("raw_hid", {})
        override_raw_hid = override.get("raw_hid", {})
        if isinstance(base_raw_hid, dict) and isinstance(override_raw_hid, dict):
            merged["raw_hid"] = {**base_raw_hid, **override_raw_hid}
        else:
            merged["raw_hid"] = override_raw_hid
        return merged

    @staticmethod
    def _parse_terminal(value: Any) -> TerminalConfiguration:
        if not isinstance(value, dict):
            raise ValueError("terminal must be a mapping")
        application = value.get("application", "terminal")
        if not isinstance(application, str) or application not in {
            "terminal",
            "wezterm",
        }:
            raise ValueError("terminal.application must be terminal or wezterm")
        return TerminalConfiguration(application=application)

    def load_macos_keycodes(self) -> dict[int, str]:
        keymap_document = self._read_mapping("keymap.yaml")
        return self._parse_macos_keycodes(keymap_document.get("macos_keycodes", {}))

    def _read_mapping(self, filename: str) -> dict[str, Any]:
        path = self._config_directory / filename
        try:
            document = yaml.safe_load(path.read_text(encoding="utf-8"))
        except FileNotFoundError as error:
            raise ValueError(f"configuration file not found: {path}") from error
        except yaml.YAMLError as error:
            raise ValueError(f"invalid YAML in {path}: {error}") from error
        if not isinstance(document, dict):
            raise ValueError(f"configuration must be a mapping: {path}")
        return document

    def _read_optional_mapping(self, filename: str) -> dict[str, Any]:
        path = self._config_directory / filename
        if not path.exists():
            return {}
        return self._read_mapping(filename)

    def _parse_agents(self, value: Any) -> tuple[AgentSlot, ...]:
        if not isinstance(value, dict):
            raise ValueError("agents must be a mapping")

        slots = tuple(self._parse_agent(number, raw) for number, raw in value.items())
        configured_numbers = {slot.number for slot in slots}
        if configured_numbers != set(range(1, 6)):
            raise ValueError("agents must configure each slot from 1 through 5")
        return tuple(sorted(slots, key=lambda slot: slot.number))

    def _parse_agent(self, number: Any, value: Any) -> AgentSlot:
        if isinstance(number, bool) or not isinstance(number, int):
            raise ValueError(f"agent slot key must be an integer: {number!r}")
        if not isinstance(value, dict):
            raise ValueError(f"agent slot {number} must be a mapping")

        provider_value = value.get("provider")
        try:
            provider = (
                AgentProvider(provider_value) if provider_value is not None else None
            )
        except ValueError as error:
            raise ValueError(
                f"unsupported provider for slot {number}: {provider_value}"
            ) from error

        return AgentSlot(
            number=number,
            provider=provider,
            project_path=self._optional_path(value.get("project_path"), number),
            worktree_path=self._optional_path(value.get("worktree_path"), number),
            tmux_session=self._optional_string(
                value.get("tmux_session"), "tmux_session", number
            ),
        )

    @staticmethod
    def _optional_path(value: Any, slot: int) -> Path | None:
        text = YamlConfigurationLoader._optional_string(value, "path", slot)
        return Path(text).expanduser() if text is not None else None

    @staticmethod
    def _optional_string(value: Any, field: str, slot: int) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} for slot {slot} must be a non-empty string")
        return value

    @staticmethod
    def _parse_keys(value: Any) -> dict[str, str]:
        if not isinstance(value, dict):
            raise ValueError("keys must be a mapping")
        if not value:
            raise ValueError("keys must not be empty")
        for key, action in value.items():
            if not isinstance(key, str) or not isinstance(action, str):
                raise ValueError("key mappings must contain string keys and actions")
        return dict(value)

    @staticmethod
    def _parse_controls(value: Any) -> tuple[ControlConfiguration, ...]:
        if not isinstance(value, dict):
            raise ValueError("controls must be a mapping")
        controls = tuple(
            YamlConfigurationLoader._parse_control(name, raw)
            for name, raw in value.items()
        )
        keys = [control.key.upper() for control in controls]
        if len(keys) != len(set(keys)):
            raise ValueError("controls must not reuse an input key")
        actions = [control.action for control in controls]
        if len(actions) != len(set(actions)):
            raise ValueError("controls must not reuse a semantic action")
        led_indices = [control.led.index for control in controls]
        if len(led_indices) != len(set(led_indices)):
            raise ValueError("controls must not reuse an LED index")
        return controls

    @staticmethod
    def _parse_control(name: Any, value: Any) -> ControlConfiguration:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("control names must be non-empty strings")
        if not isinstance(value, dict):
            raise ValueError(f"control {name} must be a mapping")
        key = value.get("key")
        action = value.get("action")
        disconnected = value.get("disconnected_behavior", "keyboard")
        if not isinstance(key, str) or not key.strip():
            raise ValueError(f"control {name}.key must be a non-empty string")
        if not isinstance(action, str) or not action.strip():
            raise ValueError(f"control {name}.action must be a non-empty string")
        try:
            event_for_action(action)
        except ValueError as error:
            raise ValueError(
                f"control {name}.action is unsupported: {action}"
            ) from error
        normalized_key = key.upper()
        if normalized_key not in {f"F{number}" for number in range(13, 21)}:
            raise ValueError(f"control {name}.key must be one of F13 through F20")
        if disconnected not in {"keyboard", "no_op"}:
            raise ValueError(
                f"control {name}.disconnected_behavior must be keyboard or no_op"
            )
        led = value.get("led")
        if not isinstance(led, dict):
            raise ValueError(f"control {name}.led must be a mapping")
        index = led.get("index")
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < 22:
            raise ValueError(f"control {name}.led.index must be from 0 through 21")
        duration = led.get("feedback_duration_ms", 300)
        if (
            isinstance(duration, bool)
            or not isinstance(duration, int)
            or not 50 <= duration <= 5000
        ):
            raise ValueError(
                f"control {name}.led.feedback_duration_ms must be from 50 through 5000"
            )
        return ControlConfiguration(
            name=name,
            key=normalized_key,
            action=action,
            disconnected_behavior=disconnected,
            led=ControlLedConfiguration(
                index=index,
                available_color=YamlConfigurationLoader._parse_color(
                    led.get("available_color", "#000000"), name, "available_color"
                ),
                feedback_color=YamlConfigurationLoader._parse_color(
                    led.get("feedback_color", "#000000"), name, "feedback_color"
                ),
                feedback_duration_ms=duration,
            ),
        )

    @staticmethod
    def _parse_color(value: Any, control: str, field: str) -> tuple[int, int, int]:
        if not isinstance(value, str) or len(value) != 7 or not value.startswith("#"):
            raise ValueError(f"control {control}.led.{field} must be #RRGGBB")
        try:
            encoded = bytes.fromhex(value[1:])
            return encoded[0], encoded[1], encoded[2]
        except ValueError as error:
            raise ValueError(
                f"control {control}.led.{field} must be #RRGGBB"
            ) from error

    @staticmethod
    def _parse_sound(value: Any) -> SoundConfiguration:
        if not isinstance(value, dict):
            raise ValueError("notifications must be a mapping")
        sound = value.get("sound", {})
        if not isinstance(sound, dict):
            raise ValueError("notifications.sound must be a mapping")
        enabled = sound.get("enabled", True)
        completed = sound.get(
            "completed",
            "/System/Library/Sounds/Glass.aiff",
        )
        if not isinstance(enabled, bool):
            raise ValueError("notifications.sound.enabled must be a boolean")
        if not isinstance(completed, str) or not completed.strip():
            raise ValueError("notifications.sound.completed must be a non-empty path")
        return SoundConfiguration(enabled=enabled, completed=completed)

    @staticmethod
    def _parse_raw_hid(value: Any) -> RawHidConfiguration:
        if not isinstance(value, dict):
            raise ValueError("device must be a mapping")
        raw_hid = value.get("raw_hid", {})
        if not isinstance(raw_hid, dict):
            raise ValueError("device.raw_hid must be a mapping")

        enabled = raw_hid.get("enabled", False)
        if not isinstance(enabled, bool):
            raise ValueError("device.raw_hid.enabled must be a boolean")

        identifiers = {}
        for field, default in (
            ("vendor_id", 0x8884),
            ("product_id", 0x0908),
            ("usage_page", 0xFF60),
            ("usage_id", 0x61),
        ):
            identifier = raw_hid.get(field, default)
            if (
                isinstance(identifier, bool)
                or not isinstance(identifier, int)
                or not 0 <= identifier <= 0xFFFF
            ):
                raise ValueError(f"device.raw_hid.{field} must fit in 16 bits")
            identifiers[field] = identifier

        serial_number = raw_hid.get("serial_number")
        if serial_number is not None and (
            not isinstance(serial_number, str) or not serial_number.strip()
        ):
            raise ValueError("device.raw_hid.serial_number must be a non-empty string")

        return RawHidConfiguration(
            enabled=enabled,
            serial_number=serial_number,
            **identifiers,
        )

    @staticmethod
    def _parse_macos_keycodes(value: Any) -> dict[int, str]:
        if not isinstance(value, dict):
            raise ValueError("macos_keycodes must be a mapping")
        for keycode, key_name in value.items():
            if (
                isinstance(keycode, bool)
                or not isinstance(keycode, int)
                or not 0 <= keycode <= 65535
            ):
                raise ValueError(
                    f"macOS keycode must be an integer from 0 through 65535: {keycode!r}"
                )
            if not isinstance(key_name, str) or not key_name.strip():
                raise ValueError(
                    f"macOS keycode {keycode} must map to a non-empty key name"
                )
        return dict(value)
