import runpy
import sys
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch


class FrozenEntryTest(unittest.TestCase):
    def test_main_return_code_becomes_process_exit_code(self) -> None:
        entry = Path(__file__).parent.parent / "scripts" / "agent_console_entry.py"

        with (
            patch("agent_console.main.main", return_value=130),
            self.assertRaises(SystemExit) as raised,
        ):
            runpy.run_path(entry, run_name="__main__")

        self.assertEqual(raised.exception.code, 130)

    def test_tty_entry_shows_progress_before_importing_main(self) -> None:
        entry = Path(__file__).parent.parent / "scripts" / "agent_console_entry.py"

        class TerminalOutput(StringIO):
            @staticmethod
            def isatty() -> bool:
                return True

        output = TerminalOutput()

        with (
            patch.object(sys, "argv", ["agent-console", "setup"]),
            patch.object(sys, "stdout", output),
            patch("importlib.import_module") as importer,
            self.assertRaises(SystemExit),
        ):
            importer.return_value.main.return_value = 0
            runpy.run_path(entry, run_name="__main__")

        self.assertIn("Starting setup", output.getvalue())
