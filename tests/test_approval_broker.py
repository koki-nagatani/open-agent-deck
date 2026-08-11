import unittest
from threading import Event, Thread

from agent_console.application.approval_broker import (
    ApprovalBroker,
    ApprovalDecision,
)


class ApprovalBrokerTest(unittest.TestCase):
    def test_resolves_one_pending_request(self) -> None:
        broker = ApprovalBroker()
        started = Event()
        decisions: list[ApprovalDecision | None] = []

        def request() -> None:
            started.set()
            decisions.append(broker.request(3, timeout=1))

        thread = Thread(target=request)
        thread.start()
        self.assertTrue(started.wait(1))
        while not broker.has_pending(3):
            pass
        broker.resolve(3, ApprovalDecision.ALLOW)
        thread.join(1)

        self.assertEqual(decisions, [ApprovalDecision.ALLOW])
        with self.assertRaisesRegex(ValueError, "no pending"):
            broker.resolve(3, ApprovalDecision.DENY)

    def test_second_press_cannot_overwrite_resolved_decision(self) -> None:
        broker = ApprovalBroker()
        started = Event()
        decisions: list[ApprovalDecision | None] = []

        def request() -> None:
            started.set()
            decisions.append(broker.request(3, timeout=1))

        thread = Thread(target=request)
        thread.start()
        self.assertTrue(started.wait(1))
        while not broker.has_pending(3):
            pass
        broker.resolve(3, ApprovalDecision.ALLOW)
        with self.assertRaisesRegex(ValueError, "no pending"):
            broker.resolve(3, ApprovalDecision.DENY)
        thread.join(1)

        self.assertEqual(decisions, [ApprovalDecision.ALLOW])

    def test_cancel_wakes_pending_request(self) -> None:
        broker = ApprovalBroker()
        started = Event()
        decisions: list[ApprovalDecision | None] = []

        def request() -> None:
            started.set()
            decisions.append(broker.request(3, timeout=30))

        thread = Thread(target=request)
        thread.start()
        self.assertTrue(started.wait(1))
        while not broker.has_pending(3):
            pass
        broker.close()
        thread.join(1)

        self.assertFalse(thread.is_alive())
        self.assertEqual(decisions, [None])

    def test_closed_broker_rejects_late_request_until_reopened(self) -> None:
        broker = ApprovalBroker()
        broker.close()

        self.assertIsNone(broker.request(3, timeout=30))
        broker.reopen()
        self.assertIsNone(broker.request(3, timeout=0.001))

    def test_times_out_and_removes_request(self) -> None:
        broker = ApprovalBroker()

        self.assertIsNone(broker.request(2, timeout=0.001))
        with self.assertRaisesRegex(ValueError, "no pending"):
            broker.resolve(2, ApprovalDecision.ALLOW)

    def test_rejects_nonpositive_timeout(self) -> None:
        with self.assertRaisesRegex(ValueError, "positive"):
            ApprovalBroker().request(1, timeout=0)


if __name__ == "__main__":
    unittest.main()
