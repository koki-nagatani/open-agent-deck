import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent_console.adapters.configuration.config_store import (
    initialize_missing_user_configuration,
    initialize_user_configuration,
    is_complete_configuration,
    packaged_configuration_directory,
    resolve_configuration_directory,
    user_configuration_directory,
)


class ConfigurationStoreTest(unittest.TestCase):
    def test_falls_back_to_packaged_defaults(self) -> None:
        with (
            tempfile.TemporaryDirectory() as home,
            patch.dict(os.environ, {}, clear=True),
            patch("pathlib.Path.home", return_value=Path(home)),
        ):
            self.assertEqual(
                resolve_configuration_directory(),
                packaged_configuration_directory(),
            )

    def test_initializes_user_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "custom"

            initialized = initialize_user_configuration(destination)

            self.assertEqual(initialized, destination)
            self.assertTrue(is_complete_configuration(destination))

    def test_first_run_initialization_starts_with_empty_agent_slots(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "custom"

            initialize_missing_user_configuration(destination, first_run=True)

            agents = (destination / "agents.yaml").read_text(encoding="utf-8")
            self.assertEqual(agents.count("provider: null"), 5)
            self.assertNotIn("provider: codex", agents)
            self.assertNotIn("provider: claude", agents)

    def test_does_not_overwrite_without_force(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory)
            initialize_user_configuration(destination)

            with self.assertRaisesRegex(ValueError, "use --force"):
                initialize_user_configuration(destination)

    def test_environment_selects_custom_directory(self) -> None:
        with patch.dict(
            os.environ,
            {"AGENT_DECK_CONFIG_DIR": "~/agent-deck-config"},
            clear=True,
        ):
            expected = Path("~/agent-deck-config").expanduser()
            self.assertEqual(user_configuration_directory(), expected)
            self.assertEqual(resolve_configuration_directory(), expected)

    def test_explicit_directory_has_highest_priority(self) -> None:
        with patch.dict(
            os.environ,
            {"AGENT_DECK_CONFIG_DIR": "/environment/config"},
            clear=True,
        ):
            self.assertEqual(
                resolve_configuration_directory(Path("~/explicit")),
                Path("~/explicit").expanduser(),
            )


if __name__ == "__main__":
    unittest.main()
