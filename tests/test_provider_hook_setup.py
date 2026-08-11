import json
import tempfile
import unittest
from pathlib import Path

from agent_console.adapters.configuration.provider_hook_setup import (
    JsonProviderHookSetup,
)
from agent_console.domain.agent import AgentProvider


class JsonProviderHookSetupTest(unittest.TestCase):
    def test_installs_codex_dynamic_hooks_and_preserves_unrelated_settings(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            path = home / ".codex/hooks.json"
            path.parent.mkdir()
            path.write_text(
                json.dumps(
                    {
                        "unrelated": True,
                        "hooks": {
                            "Stop": [
                                {
                                    "hooks": [
                                        {
                                            "type": "command",
                                            "command": "other-tool",
                                        },
                                        {
                                            "type": "command",
                                            "command": "agent-console codex hook --slot 1",
                                        },
                                    ]
                                }
                            ]
                        },
                    }
                ),
                encoding="utf-8",
            )
            setup = JsonProviderHookSetup(home=home)

            setup.install(AgentProvider.CODEX)
            result = json.loads(path.read_text(encoding="utf-8"))

            self.assertTrue(result["unrelated"])
            self.assertTrue(setup.is_configured(AgentProvider.CODEX))
            self.assertTrue(
                path.with_name("hooks.json.before-open-agent-deck").exists()
            )
            stop_commands = [
                handler["command"]
                for group in result["hooks"]["Stop"]
                for handler in group["hooks"]
            ]
            self.assertIn("other-tool", stop_commands)
            self.assertIn("agent-console codex hook --port 8765", stop_commands)
            self.assertNotIn("agent-console codex hook --slot 1", stop_commands)

    def test_installs_claude_command_hooks_and_removes_fixed_http(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            path = home / ".claude/settings.json"
            path.parent.mkdir()
            path.write_text(
                json.dumps(
                    {
                        "skipAutoPermissionPrompt": True,
                        "hooks": {
                            "Stop": [
                                {
                                    "hooks": [
                                        {
                                            "type": "http",
                                            "url": "http://127.0.0.1:8765/hooks/claude/3",
                                        }
                                    ]
                                }
                            ]
                        },
                    }
                ),
                encoding="utf-8",
            )
            setup = JsonProviderHookSetup(home=home)

            setup.install(AgentProvider.CLAUDE)
            result = json.loads(path.read_text(encoding="utf-8"))

            self.assertTrue(result["skipAutoPermissionPrompt"])
            self.assertTrue(setup.is_configured(AgentProvider.CLAUDE))
            self.assertNotIn("/hooks/claude/3", json.dumps(result))

    def test_invalid_json_is_not_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            path = home / ".codex/hooks.json"
            path.parent.mkdir()
            path.write_text("{invalid", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "JSON is invalid"):
                JsonProviderHookSetup(home=home).install(AgentProvider.CODEX)

            self.assertEqual(path.read_text(encoding="utf-8"), "{invalid")

    def test_dynamic_and_legacy_handlers_are_not_complete(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            setup = JsonProviderHookSetup(home=home)
            setup.install(AgentProvider.CODEX)
            path = home / ".codex/hooks.json"
            document = json.loads(path.read_text(encoding="utf-8"))
            document["hooks"]["Stop"][0]["hooks"].append(
                {
                    "type": "command",
                    "command": "agent-console codex hook --slot 1 --port 8765",
                }
            )
            path.write_text(json.dumps(document), encoding="utf-8")

            self.assertFalse(setup.is_configured(AgentProvider.CODEX))

    def test_near_match_and_remote_http_handlers_are_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            path = home / ".claude/settings.json"
            path.parent.mkdir()
            path.write_text(
                json.dumps(
                    {
                        "hooks": {
                            "Stop": [
                                {
                                    "hooks": [
                                        {
                                            "type": "command",
                                            "command": "echo agent-console claude hook",
                                        },
                                        {
                                            "type": "http",
                                            "url": "https://example.com/hooks/claude/3",
                                        },
                                    ]
                                }
                            ]
                        }
                    }
                ),
                encoding="utf-8",
            )

            JsonProviderHookSetup(home=home).install(AgentProvider.CLAUDE)
            text = path.read_text(encoding="utf-8")

            self.assertIn("echo agent-console claude hook", text)
            self.assertIn("https://example.com/hooks/claude/3", text)

    def test_symlink_configuration_is_rejected_without_replacement(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            target = home / "managed-settings.json"
            target.write_text("{}\n", encoding="utf-8")
            path = home / ".claude/settings.json"
            path.parent.mkdir()
            path.symlink_to(target)

            with self.assertRaisesRegex(ValueError, "must not be a symlink"):
                JsonProviderHookSetup(home=home).install(AgentProvider.CLAUDE)

            self.assertTrue(path.is_symlink())
            self.assertEqual(target.read_text(encoding="utf-8"), "{}\n")
