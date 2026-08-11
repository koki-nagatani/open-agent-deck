import unittest

from agent_console.application.bridge import Bridge
from agent_console.application.event_router import AgentSelect


class FixedInput:
    def __init__(self, keys: list[str]) -> None:
        self._keys = keys

    def read_keys(self):
        yield from self._keys


class Decoder:
    def event_for_key(self, key: str) -> AgentSelect:
        if key == "INVALID":
            raise ValueError("invalid key")
        return AgentSelect(int(key))


class RecordingRouter:
    def __init__(self) -> None:
        self.slots: list[int] = []

    def route(self, event: AgentSelect) -> None:
        self.slots.append(event.slot)


class RecordingReporter:
    def __init__(self) -> None:
        self.lifecycle: list[str] = []
        self.rejections: list[tuple[str, str]] = []

    def started(self) -> None:
        self.lifecycle.append("started")

    def rejected(self, key: str, error: ValueError) -> None:
        self.rejections.append((key, str(error)))

    def stopped(self) -> None:
        self.lifecycle.append("stopped")


class BridgeTest(unittest.TestCase):
    def test_processes_keys_until_input_ends(self) -> None:
        router = RecordingRouter()
        reporter = RecordingReporter()
        bridge = Bridge(FixedInput(["1", "3"]), Decoder(), router, reporter)

        bridge.run()

        self.assertEqual(router.slots, [1, 3])
        self.assertEqual(reporter.lifecycle, ["started", "stopped"])

    def test_rejects_invalid_key_and_continues(self) -> None:
        router = RecordingRouter()
        reporter = RecordingReporter()
        bridge = Bridge(FixedInput(["1", "INVALID", "3"]), Decoder(), router, reporter)

        bridge.run()

        self.assertEqual(router.slots, [1, 3])
        self.assertEqual(reporter.rejections, [("INVALID", "invalid key")])

    def test_reports_stopped_when_input_fails(self) -> None:
        class FailingInput:
            def read_keys(self):
                yield "1"
                raise RuntimeError("input disconnected")

        reporter = RecordingReporter()
        bridge = Bridge(FailingInput(), Decoder(), RecordingRouter(), reporter)

        with self.assertRaisesRegex(RuntimeError, "input disconnected"):
            bridge.run()

        self.assertEqual(reporter.lifecycle, ["started", "stopped"])

    def test_reports_stopped_when_interrupted(self) -> None:
        class InterruptedInput:
            def read_keys(self):
                yield "1"
                raise KeyboardInterrupt

        reporter = RecordingReporter()
        bridge = Bridge(InterruptedInput(), Decoder(), RecordingRouter(), reporter)

        with self.assertRaises(KeyboardInterrupt):
            bridge.run()

        self.assertEqual(reporter.lifecycle, ["started", "stopped"])

    def test_does_not_report_started_when_input_initialization_fails(self) -> None:
        class UnavailableInput:
            def read_keys(self):
                raise ValueError("permission denied")

        reporter = RecordingReporter()
        bridge = Bridge(UnavailableInput(), Decoder(), RecordingRouter(), reporter)

        with self.assertRaisesRegex(ValueError, "permission denied"):
            bridge.run()

        self.assertEqual(reporter.lifecycle, [])

    def test_closes_input_when_start_reporting_fails(self) -> None:
        class CloseRecordingIterator:
            def __init__(self) -> None:
                self.closed = False

            def __iter__(self):
                return self

            def __next__(self):
                raise StopIteration

            def close(self) -> None:
                self.closed = True

        class PreparedInput:
            def __init__(self, keys) -> None:
                self.keys = keys

            def read_keys(self):
                return self.keys

        class FailingReporter(RecordingReporter):
            def started(self) -> None:
                raise RuntimeError("report unavailable")

        keys = CloseRecordingIterator()
        reporter = FailingReporter()
        bridge = Bridge(PreparedInput(keys), Decoder(), RecordingRouter(), reporter)

        with self.assertRaisesRegex(RuntimeError, "report unavailable"):
            bridge.run()

        self.assertTrue(keys.closed)
        self.assertEqual(reporter.lifecycle, [])


if __name__ == "__main__":
    unittest.main()
