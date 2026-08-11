import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from threading import Event, Thread
from typing import Protocol


class CommandRunner(Protocol):
    def __call__(
        self,
        command: Sequence[str],
        *,
        check: bool,
        stderr: int,
        stdout: int,
        text: bool,
        timeout: float,
    ) -> subprocess.CompletedProcess[str]: ...


@dataclass(slots=True)
class TmuxClientMonitor:
    on_last_detached: Callable[[], None]
    reporter: Callable[[str], None] = lambda _message: None
    executable: str = "tmux"
    runner: CommandRunner = subprocess.run
    interval_seconds: float = 1.0
    _stop: Event = field(default_factory=Event, init=False, repr=False)
    _thread: Thread | None = field(default=None, init=False, repr=False)
    _had_attached_client: bool = field(default=False, init=False, repr=False)

    def start(self) -> None:
        if self._thread is not None:
            raise ValueError("tmux client monitor has already started")
        if self.interval_seconds <= 0:
            raise ValueError("tmux client monitor interval must be positive")
        self._thread = Thread(
            target=self._run,
            name="open-agent-tmux-client-monitor",
            daemon=True,
        )
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
        self._thread = None

    def poll_once(self) -> None:
        attached = self._has_attached_clients()
        if attached:
            self._had_attached_client = True
        elif self._had_attached_client:
            self._had_attached_client = False
            self.on_last_detached()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.poll_once()
            except ValueError as error:
                self.reporter(f"tmux client monitor: {error}")
            self._stop.wait(self.interval_seconds)

    def _has_attached_clients(self) -> bool:
        try:
            result = self.runner(
                [self.executable, "list-clients", "-F", "#{client_name}"],
                check=False,
                stderr=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                timeout=1.0,
            )
        except subprocess.TimeoutExpired as error:
            raise ValueError("tmux client query timed out") from error
        except OSError as error:
            raise ValueError(f"tmux client query failed: {error}") from error
        if result.returncode == 0:
            return any(line.strip() for line in (result.stdout or "").splitlines())
        detail = (result.stderr or "").strip()
        if result.returncode == 1 and "no server running" in detail.lower():
            return False
        raise ValueError(f"tmux client query failed: {detail or 'unknown tmux error'}")
