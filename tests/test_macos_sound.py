import subprocess
import unittest
from pathlib import Path
from typing import Any

from agent_console.adapters.output.macos_sound import MacOSSoundOutput


class MacOSSoundOutputTest(unittest.TestCase):
    def test_plays_configured_sound_without_waiting(self) -> None:
        calls: list[tuple[list[str], dict[str, Any]]] = []

        def record(command: list[str], **options: Any) -> object:
            calls.append((command, options))
            return object()

        MacOSSoundOutput(
            Path("/System/Library/Sounds/Glass.aiff"),
            runner=record,
            executor=lambda task: task(),
        ).completed(3)

        self.assertEqual(
            calls,
            [
                (
                    ["afplay", "/System/Library/Sounds/Glass.aiff"],
                    {
                        "check": False,
                        "stdout": subprocess.DEVNULL,
                        "stderr": subprocess.DEVNULL,
                    },
                )
            ],
        )

    def test_sound_failure_does_not_reject_state_notification(self) -> None:
        def fail(command: list[str], **options: Any) -> object:
            del command, options
            raise OSError("afplay unavailable")

        MacOSSoundOutput(
            Path("/missing.aiff"),
            runner=fail,
            executor=lambda task: task(),
        ).completed(3)

    def test_dispatches_playback_without_running_it_inline(self) -> None:
        tasks: list[Any] = []

        MacOSSoundOutput(
            Path("/System/Library/Sounds/Glass.aiff"),
            executor=lambda task: tasks.append(task),
        ).completed(3)

        self.assertEqual(len(tasks), 1)


if __name__ == "__main__":
    unittest.main()
