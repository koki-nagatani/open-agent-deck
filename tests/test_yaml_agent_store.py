import tempfile
import unittest
from pathlib import Path

import yaml

from agent_console.adapters.configuration.yaml_agent_store import (
    YamlAgentConfigurationStore,
)
from agent_console.domain.agent import AgentProvider, AgentSlot


class YamlAgentConfigurationStoreTest(unittest.TestCase):
    def test_replaces_only_empty_slot_and_preserves_other_sections(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config_directory = Path(directory)
            path = config_directory / "agents.yaml"
            path.write_text(
                "# Keep this document comment.\n"
                "defaults: &defaults {project_path: /shared}\n"
                "agents:\n"
                "  1: {provider: codex, project_path: /one, tmux_session: agent-1}\n"
                "  2: {provider: null}\n"
                "notifications:\n  sound: {enabled: false}\n"
                "metadata: *defaults\n",
                encoding="utf-8",
            )
            YamlAgentConfigurationStore(config_directory).replace_empty_slot(
                AgentSlot(
                    2,
                    AgentProvider.CLAUDE,
                    Path("/project"),
                    Path("/worktree"),
                    "agent-2",
                )
            )
            document = yaml.safe_load(path.read_text(encoding="utf-8"))
            updated_text = path.read_text(encoding="utf-8")

        self.assertEqual(document["agents"][1]["provider"], "codex")
        self.assertEqual(document["agents"][2]["provider"], "claude")
        self.assertEqual(document["agents"][2]["worktree_path"], "/worktree")
        self.assertFalse(document["notifications"]["sound"]["enabled"])
        self.assertIn("# Keep this document comment.", updated_text)
        self.assertIn("defaults: &defaults", updated_text)
        self.assertIn("metadata: *defaults", updated_text)
        self.assertIn(
            "1: {provider: codex, project_path: /one, tmux_session: agent-1}",
            updated_text,
        )

    def test_rejects_slot_that_became_occupied(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config_directory = Path(directory)
            (config_directory / "agents.yaml").write_text(
                "agents:\n  2: {provider: codex}\n",
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "became occupied"):
                YamlAgentConfigurationStore(config_directory).replace_empty_slot(
                    AgentSlot(2, AgentProvider.CLAUDE)
                )

    def test_replaces_block_style_slot_without_joining_the_next_slot(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config_directory = Path(directory)
            path = config_directory / "agents.yaml"
            path.write_text(
                "agents:\n"
                "  1:\n    provider: null\n"
                "  2:\n    provider: null\n"
                "  # Keep note for slot 3.\n"
                "  3:\n    provider: null\n"
                "  4:\n    provider: null\n"
                "  5:\n    provider: null\n"
                "notifications:\n  sound: {enabled: true}\n",
                encoding="utf-8",
            )

            YamlAgentConfigurationStore(config_directory).replace_empty_slot(
                AgentSlot(2, AgentProvider.CODEX, Path("/project"), None, "agent-2")
            )
            text = path.read_text(encoding="utf-8")
            updated = yaml.safe_load(text)

        self.assertEqual(updated["agents"][2]["provider"], "codex")
        self.assertIsNone(updated["agents"][3]["provider"])
        self.assertTrue(updated["notifications"]["sound"]["enabled"])
        self.assertIn("# Keep note for slot 3.", text)

    def test_replaces_alias_target_without_removing_its_anchor(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config_directory = Path(directory)
            path = config_directory / "agents.yaml"
            path.write_text(
                "empty: &empty {provider: null}\n"
                "agents:\n"
                "  1: *empty\n"
                "  2: *empty\n"
                "  3: *empty\n"
                "  4: *empty\n"
                "  5: *empty\n",
                encoding="utf-8",
            )

            YamlAgentConfigurationStore(config_directory).replace_empty_slot(
                AgentSlot(2, AgentProvider.CLAUDE, Path("/project"), None, "agent-2")
            )
            text = path.read_text(encoding="utf-8")
            updated = yaml.safe_load(text)

        self.assertIn("empty: &empty", text)
        self.assertEqual(updated["agents"][2]["provider"], "claude")
        self.assertIsNone(updated["agents"][1]["provider"])

    def test_last_slot_preserves_comment_before_following_section(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config_directory = Path(directory)
            path = config_directory / "agents.yaml"
            path.write_text(
                "agents:\n"
                "  1: {provider: null}\n"
                "  2: {provider: null}\n"
                "  3: {provider: null}\n"
                "  4: {provider: null}\n"
                "  5:\n    provider: null\n"
                "# Keep notifications note.\n"
                "notifications:\n  sound: {enabled: true}\n",
                encoding="utf-8",
            )

            YamlAgentConfigurationStore(config_directory).replace_empty_slot(
                AgentSlot(5, AgentProvider.CODEX, Path("/project"), None, "agent-5")
            )
            text = path.read_text(encoding="utf-8")
            updated = yaml.safe_load(text)

        self.assertIn("# Keep notifications note.", text)
        self.assertEqual(updated["agents"][5]["provider"], "codex")
        self.assertTrue(updated["notifications"]["sound"]["enabled"])

    def test_replaces_all_old_fields_across_internal_blank_line(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config_directory = Path(directory)
            path = config_directory / "agents.yaml"
            path.write_text(
                "agents:\n"
                "  1: {provider: null}\n"
                "  2:\n"
                "    provider: null\n"
                "\n"
                "    project_path: /old\n"
                "    tmux_session: old\n"
                "  3: {provider: null}\n"
                "  4: {provider: null}\n"
                "  5: {provider: null}\n",
                encoding="utf-8",
            )

            YamlAgentConfigurationStore(config_directory).replace_empty_slot(
                AgentSlot(2, AgentProvider.CODEX, Path("/new"), None, "agent-2")
            )
            text = path.read_text(encoding="utf-8")
            updated = yaml.safe_load(text)

        self.assertNotIn("/old", text)
        self.assertEqual(updated["agents"][2]["project_path"], "/new")
        self.assertEqual(updated["agents"][2]["tmux_session"], "agent-2")

    def test_clears_only_selected_slot_and_preserves_comments(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config_directory = Path(directory)
            path = config_directory / "agents.yaml"
            path.write_text(
                "agents:\n"
                "  1: {provider: codex, project_path: /one, tmux_session: agent-1}\n"
                "  # Keep slot 2 note.\n"
                "  2: {provider: claude, project_path: /two, tmux_session: agent-2}\n"
                "  3: {provider: null}\n",
                encoding="utf-8",
            )

            YamlAgentConfigurationStore(config_directory).clear_slot(2)
            text = path.read_text(encoding="utf-8")
            updated = yaml.safe_load(text)

        self.assertEqual(updated["agents"][1]["provider"], "codex")
        self.assertEqual(
            updated["agents"][2],
            {"provider": None, "project_path": None, "tmux_session": None},
        )
        self.assertIn("# Keep slot 2 note.", text)

    def test_rejects_clearing_empty_slot(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config_directory = Path(directory)
            (config_directory / "agents.yaml").write_text(
                "agents:\n  2: {provider: null}\n",
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "already empty"):
                YamlAgentConfigurationStore(config_directory).clear_slot(2)


if __name__ == "__main__":
    unittest.main()
