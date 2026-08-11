import subprocess
import unittest
from collections.abc import Sequence
from threading import Event

from agent_console.adapters.service.tmux_client_monitor import TmuxClientMonitor


class RecordingRunner:
    def __init__(
        self,
        outputs: list[str],
        *,
        return_codes: list[int] | None = None,
        errors: list[str] | None = None,
    ) -> None:
        self.outputs = iter(outputs)
        self.return_codes = iter(return_codes or [])
        self.errors = iter(errors or [])
        self.commands: list[list[str]] = []

    def __call__(
        self,
        command: Sequence[str],
        *,
        check: bool,
        stderr: int,
        stdout: int,
        text: bool,
        timeout: float,
    ) -> subprocess.CompletedProcess[str]:
        del check, stderr, stdout, text, timeout
        self.commands.append(list(command))
        return subprocess.CompletedProcess(
            command,
            next(self.return_codes, 0),
            next(self.outputs, ""),
            next(self.errors, ""),
        )


class TmuxClientMonitorTest(unittest.TestCase):
    def test_clears_only_on_transition_from_attached_to_none(self) -> None:
        cleared: list[str] = []
        runner = RecordingRunner(["/dev/ttys001\n", "", ""])
        monitor = TmuxClientMonitor(
            on_last_detached=lambda: cleared.append("clear"),
            runner=runner,
        )

        monitor.poll_once()
        monitor.poll_once()
        monitor.poll_once()

        self.assertEqual(cleared, ["clear"])
        self.assertEqual(
            runner.commands[0],
            ["tmux", "list-clients", "-F", "#{client_name}"],
        )

    def test_no_server_counts_as_no_clients_after_prior_attachment(self) -> None:
        cleared: list[str] = []
        runner = RecordingRunner(
            ["client\n", ""],
            return_codes=[0, 1],
            errors=["", "no server running on /tmp/tmux"],
        )
        monitor = TmuxClientMonitor(
            on_last_detached=lambda: cleared.append("clear"),
            runner=runner,
        )

        monitor.poll_once()
        monitor.poll_once()

        self.assertEqual(cleared, ["clear"])

    def test_operational_error_does_not_clear(self) -> None:
        cleared: list[str] = []
        runner = RecordingRunner(
            ["client\n", ""],
            return_codes=[0, 2],
            errors=["", "protocol error"],
        )
        monitor = TmuxClientMonitor(
            on_last_detached=lambda: cleared.append("clear"),
            runner=runner,
        )
        monitor.poll_once()

        with self.assertRaisesRegex(ValueError, "protocol error"):
            monitor.poll_once()

        self.assertEqual(cleared, [])

    def test_query_timeout_is_reported_without_detach(self) -> None:
        def timeout_runner(*_args: object, **_kwargs: object):
            raise subprocess.TimeoutExpired(["tmux", "list-clients"], 1)

        monitor = TmuxClientMonitor(
            on_last_detached=lambda: self.fail("must not clear"),
            runner=timeout_runner,  # type: ignore[arg-type]
        )

        with self.assertRaisesRegex(ValueError, "timed out"):
            monitor.poll_once()

    def test_close_joins_monitor_after_bounded_query_timeout(self) -> None:
        reported = Event()

        def timeout_runner(*_args: object, **kwargs: object):
            self.assertEqual(kwargs["timeout"], 1.0)
            raise subprocess.TimeoutExpired(["tmux", "list-clients"], 1)

        monitor = TmuxClientMonitor(
            on_last_detached=lambda: self.fail("must not clear"),
            reporter=lambda _message: reported.set(),
            runner=timeout_runner,  # type: ignore[arg-type]
            interval_seconds=0.01,
        )
        monitor.start()
        self.assertTrue(reported.wait(timeout=1))

        monitor.close()

        self.assertIsNone(monitor._thread)
