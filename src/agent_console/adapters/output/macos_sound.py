import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from threading import Thread
from typing import Any

ProcessRunner = Callable[..., Any]
TaskExecutor = Callable[[Callable[[], None]], None]


def run_in_daemon_thread(task: Callable[[], None]) -> None:
    Thread(target=task, daemon=True, name="agent-console-sound").start()


@dataclass(frozen=True, slots=True)
class MacOSSoundOutput:
    completed_sound: Path
    executable: str = "afplay"
    runner: ProcessRunner = subprocess.run
    executor: TaskExecutor = run_in_daemon_thread

    def completed(self, slot: int) -> None:
        del slot
        self.executor(self._play)

    def _play(self) -> None:
        try:
            self.runner(
                self._command(),
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            # Sound is advisory and must never reject a provider state update.
            return

    def _command(self) -> Sequence[str]:
        return [self.executable, str(self.completed_sound)]
