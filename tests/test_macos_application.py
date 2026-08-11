import subprocess
import unittest
from unittest.mock import patch

from agent_console.adapters.service.macos_application import (
    activate_macos_application,
)


class MacOSApplicationTest(unittest.TestCase):
    @patch("agent_console.adapters.service.macos_application.subprocess.run")
    def test_raises_wezterm_tmux_window_after_activation(self, run) -> None:
        self.assertTrue(activate_macos_application("com.github.wez.wezterm"))

        command = run.call_args.args[0]
        self.assertEqual(command[:2], ["/usr/bin/osascript", "-e"])
        self.assertIn('application id "com.github.wez.wezterm"', command[2])
        self.assertIn('window "tmux"', command[4])
        self.assertIn('action "AXRaise"', command[4])

    @patch("agent_console.adapters.service.macos_application.subprocess.run")
    def test_terminal_activation_does_not_raise_wezterm_window(self, run) -> None:
        self.assertTrue(activate_macos_application("com.apple.Terminal"))

        command = run.call_args.args[0]
        self.assertEqual(len(command), 3)
        self.assertIn('application id "com.apple.Terminal"', command[2])

    @patch("agent_console.adapters.service.macos_application.subprocess.run")
    def test_preserves_activation_error_detail(self, run) -> None:
        run.side_effect = subprocess.CalledProcessError(
            1, ["osascript"], stderr="activation failed"
        )

        with self.assertRaisesRegex(ValueError, "activation failed"):
            activate_macos_application("com.github.wez.wezterm")


if __name__ == "__main__":
    unittest.main()
