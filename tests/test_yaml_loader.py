import tempfile
import unittest
from pathlib import Path

from agent_console.adapters.configuration.yaml_loader import YamlConfigurationLoader
from agent_console.domain.agent import AgentProvider


class YamlConfigurationLoaderTest(unittest.TestCase):
    def test_setup_preferences_override_machine_specific_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config_directory = Path(directory)
            defaults = (
                Path(__file__).parents[1]
                / "src"
                / "agent_console"
                / "resources"
                / "default"
            )
            for name in ("agents.yaml", "keymap.yaml"):
                (config_directory / name).write_bytes((defaults / name).read_bytes())
            agents_path = config_directory / "agents.yaml"
            agents_path.write_text(
                agents_path.read_text(encoding="utf-8")
                .replace("vendor_id: 0x8884", "vendor_id: 0x1234")
                .replace("product_id: 0x0908", "product_id: 0xabcd")
                .replace("serial_number: null", "serial_number: custom-device"),
                encoding="utf-8",
            )
            (config_directory / "setup.yaml").write_text(
                "terminal:\n  application: wezterm\n"
                "agent:\n  default_provider: claude\n"
                "device:\n  raw_hid:\n    enabled: true\n",
                encoding="utf-8",
            )

            configuration = YamlConfigurationLoader(config_directory).load()

        self.assertEqual(configuration.terminal.application, "wezterm")
        self.assertEqual(configuration.default_provider, AgentProvider.CLAUDE)
        self.assertTrue(configuration.raw_hid.enabled)
        self.assertEqual(configuration.raw_hid.vendor_id, 0x1234)
        self.assertEqual(configuration.raw_hid.product_id, 0xABCD)
        self.assertEqual(configuration.raw_hid.serial_number, "custom-device")

    def test_rejects_invalid_default_provider(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config_directory = Path(directory)
            defaults = (
                Path(__file__).parents[1]
                / "src"
                / "agent_console"
                / "resources"
                / "default"
            )
            for name in ("agents.yaml", "keymap.yaml"):
                (config_directory / name).write_bytes((defaults / name).read_bytes())
            (config_directory / "setup.yaml").write_text(
                "agent:\n  default_provider: unknown\n",
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "codex or claude"):
                YamlConfigurationLoader(config_directory).load()

    def test_loads_agents_and_keymap(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config_directory = Path(directory)
            (config_directory / "agents.yaml").write_text(
                """\
agents:
  1: {provider: claude, project_path: ~/project, tmux_session: agent-1}
  2: {provider: null}
  3: {provider: null}
  4: {provider: codex}
  5: {provider: null}
notifications:
  sound:
    enabled: false
    completed: ~/sounds/done.aiff
device:
  raw_hid:
    enabled: true
    vendor_id: 0x1234
    product_id: 0xabcd
    usage_page: 0xff00
    usage_id: 0x42
    serial_number: device-1
terminal:
  application: wezterm
""",
                encoding="utf-8",
            )
            (config_directory / "keymap.yaml").write_text(
                """\
keys:
  Shift+F13: view.diff
controls:
  agent_3:
    key: F15
    action: agent.select.3
    disconnected_behavior: keyboard
    led: {index: 2}
  approval_accept:
    key: F20
    action: approval.accept
    disconnected_behavior: no_op
    led:
      index: 17
      available_color: "#00ff00"
      feedback_color: "#12ab34"
      feedback_duration_ms: 450
macos_keycodes:
  126: F23
""",
                encoding="utf-8",
            )

            configuration = YamlConfigurationLoader(config_directory).load()
            macos_keycodes = YamlConfigurationLoader(
                config_directory
            ).load_macos_keycodes()

        self.assertEqual(configuration.agents[0].provider, AgentProvider.CLAUDE)
        self.assertTrue(configuration.agents[0].project_path.is_absolute())
        self.assertEqual(configuration.agents[3].provider, AgentProvider.CODEX)
        self.assertFalse(configuration.sound.enabled)
        self.assertEqual(configuration.sound.completed, "~/sounds/done.aiff")
        self.assertTrue(configuration.raw_hid.enabled)
        self.assertEqual(configuration.raw_hid.vendor_id, 0x1234)
        self.assertEqual(configuration.raw_hid.product_id, 0xABCD)
        self.assertEqual(configuration.raw_hid.usage_page, 0xFF00)
        self.assertEqual(configuration.raw_hid.usage_id, 0x42)
        self.assertEqual(configuration.raw_hid.serial_number, "device-1")
        self.assertEqual(configuration.terminal.application, "wezterm")
        self.assertEqual(configuration.keys["F15"], "agent.select.3")
        self.assertEqual(configuration.keys["F20"], "approval.accept")
        self.assertEqual(len(configuration.controls), 2)
        approval = configuration.controls[1]
        self.assertEqual(approval.disconnected_behavior, "no_op")
        self.assertEqual(approval.led.index, 17)
        self.assertEqual(approval.led.available_color, (0, 255, 0))
        self.assertEqual(approval.led.feedback_color, (18, 171, 52))
        self.assertEqual(approval.led.feedback_duration_ms, 450)
        self.assertEqual(macos_keycodes, {126: "F23"})

    def test_rejects_conflicting_control_configuration(self) -> None:
        cases = (
            (
                "keys:\n  F20: approval.accept\ncontrols:\n"
                "  accept: {key: F20, action: approval.accept, led: {index: 17}}\n",
                "also configured",
            ),
            (
                "keys:\n  X: agent.focus\ncontrols:\n"
                "  first: {key: F20, action: approval.accept, led: {index: 17}}\n"
                "  second: {key: F20, action: approval.reject, led: {index: 18}}\n",
                "reuse an input key",
            ),
            (
                "keys:\n  X: agent.focus\ncontrols:\n"
                "  first: {key: F20, action: approval.accept, led: {index: 17}}\n"
                "  second: {key: F19, action: approval.reject, led: {index: 17}}\n",
                "reuse an LED index",
            ),
            (
                "keys:\n  X: agent.focus\ncontrols:\n"
                "  first: {key: F20, action: approval.accept, led: {index: 17}}\n"
                "  second: {key: F19, action: approval.accept, led: {index: 18}}\n",
                "reuse a semantic action",
            ),
        )
        for keymap, message in cases:
            with (
                self.subTest(message=message),
                tempfile.TemporaryDirectory() as directory,
            ):
                config_directory = Path(directory)
                (config_directory / "agents.yaml").write_text(
                    "agents:\n"
                    "  1: {provider: null}\n"
                    "  2: {provider: null}\n"
                    "  3: {provider: null}\n"
                    "  4: {provider: null}\n"
                    "  5: {provider: null}\n",
                    encoding="utf-8",
                )
                (config_directory / "keymap.yaml").write_text(
                    keymap,
                    encoding="utf-8",
                )

                with self.assertRaisesRegex(ValueError, message):
                    YamlConfigurationLoader(config_directory).load()

    def test_sound_defaults_for_existing_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config_directory = Path(directory)
            (config_directory / "agents.yaml").write_text(
                """\
agents:
  1: {provider: null}
  2: {provider: null}
  3: {provider: claude}
  4: {provider: null}
  5: {provider: null}
""",
                encoding="utf-8",
            )
            (config_directory / "keymap.yaml").write_text(
                "keys:\n  F15: agent.select.3\n",
                encoding="utf-8",
            )

            sound = YamlConfigurationLoader(config_directory).load().sound

        self.assertTrue(sound.enabled)
        self.assertEqual(sound.completed, "/System/Library/Sounds/Glass.aiff")

    def test_terminal_defaults_and_validation(self) -> None:
        self.assertEqual(
            YamlConfigurationLoader._parse_terminal({}).application,
            "terminal",
        )
        for invalid in ("other", ["wezterm"], {"name": "wezterm"}):
            with (
                self.subTest(invalid=invalid),
                self.assertRaisesRegex(ValueError, "terminal or wezterm"),
            ):
                YamlConfigurationLoader._parse_terminal({"application": invalid})

    def test_raw_hid_defaults_to_disabled_for_existing_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config_directory = Path(directory)
            (config_directory / "agents.yaml").write_text(
                """\
agents:
  1: {provider: null}
  2: {provider: null}
  3: {provider: claude}
  4: {provider: null}
  5: {provider: null}
""",
                encoding="utf-8",
            )
            (config_directory / "keymap.yaml").write_text(
                "keys:\n  F15: agent.select.3\n",
                encoding="utf-8",
            )

            raw_hid = YamlConfigurationLoader(config_directory).load().raw_hid

        self.assertFalse(raw_hid.enabled)
        self.assertEqual(raw_hid.vendor_id, 0x8884)
        self.assertEqual(raw_hid.product_id, 0x0908)

    def test_rejects_invalid_raw_hid_configuration(self) -> None:
        invalid_sections = (
            'enabled: "yes"',
            "vendor_id: true",
            "product_id: 65536",
            "usage_page: -1",
            "usage_id: invalid",
            "serial_number: ''",
        )
        for section in invalid_sections:
            with (
                self.subTest(section=section),
                tempfile.TemporaryDirectory() as directory,
            ):
                config_directory = Path(directory)
                (config_directory / "agents.yaml").write_text(
                    f"""\
agents:
  1: {{provider: null}}
  2: {{provider: null}}
  3: {{provider: null}}
  4: {{provider: null}}
  5: {{provider: null}}
device:
  raw_hid:
    {section}
""",
                    encoding="utf-8",
                )
                (config_directory / "keymap.yaml").write_text(
                    "keys:\n  F15: agent.select.3\n",
                    encoding="utf-8",
                )

                with self.assertRaises(ValueError):
                    YamlConfigurationLoader(config_directory).load()

    def test_macos_keycodes_are_optional_for_existing_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config_directory = Path(directory)
            (config_directory / "keymap.yaml").write_text(
                "keys:\n  F15: agent.select.3\n",
                encoding="utf-8",
            )

            keycodes = YamlConfigurationLoader(config_directory).load_macos_keycodes()

        self.assertEqual(keycodes, {})

    def test_requires_all_five_agent_slots(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config_directory = Path(directory)
            (config_directory / "agents.yaml").write_text(
                "agents:\n  1: {provider: null}\n",
                encoding="utf-8",
            )
            (config_directory / "keymap.yaml").write_text(
                "keys:\n  F13: agent.select.1\n",
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "each slot"):
                YamlConfigurationLoader(config_directory).load()


if __name__ == "__main__":
    unittest.main()
