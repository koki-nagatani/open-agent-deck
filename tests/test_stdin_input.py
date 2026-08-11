import io
import unittest

from agent_console.adapters.input.stdin_input import StdinConsoleInput


class StdinConsoleInputTest(unittest.TestCase):
    def test_yields_trimmed_nonempty_keys(self) -> None:
        input_source = StdinConsoleInput(io.StringIO(" F15 \n\nF23\n"))

        self.assertEqual(list(input_source.read_keys()), ["F15", "F23"])


if __name__ == "__main__":
    unittest.main()
