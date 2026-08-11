import unittest

from agent_console.adapters.output.approval_fanout import ApprovalDecisionFanout


class RecordingApprovalOutput:
    def __init__(self) -> None:
        self.decisions: list[tuple[str, int]] = []

    def accepted(self, slot: int) -> None:
        self.decisions.append(("accepted", slot))

    def rejected(self, slot: int) -> None:
        self.decisions.append(("rejected", slot))


class ApprovalDecisionFanoutTest(unittest.TestCase):
    def test_forwards_each_decision_to_every_output(self) -> None:
        first = RecordingApprovalOutput()
        second = RecordingApprovalOutput()
        fanout = ApprovalDecisionFanout((first, second))

        fanout.accepted(3)
        fanout.rejected(4)

        expected = [("accepted", 3), ("rejected", 4)]
        self.assertEqual(first.decisions, expected)
        self.assertEqual(second.decisions, expected)


if __name__ == "__main__":
    unittest.main()
