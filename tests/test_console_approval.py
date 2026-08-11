import unittest
from io import StringIO

from agent_console.adapters.output.console_approval import (
    ConsoleApprovalDecisionOutput,
)


class ConsoleApprovalDecisionOutputTest(unittest.TestCase):
    def test_distinguishes_accept_and_reject(self) -> None:
        stream = StringIO()
        output = ConsoleApprovalDecisionOutput(stream)

        output.accepted(3)
        output.rejected(3)

        self.assertEqual(
            stream.getvalue().splitlines(),
            [
                "Approval decision for agent 3: accepted",
                "Approval decision for agent 3: rejected",
            ],
        )


if __name__ == "__main__":
    unittest.main()
