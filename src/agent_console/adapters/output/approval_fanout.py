from dataclasses import dataclass

from agent_console.application.ports.approval_decision_output import (
    ApprovalDecisionOutput,
)


@dataclass(frozen=True, slots=True)
class ApprovalDecisionFanout:
    outputs: tuple[ApprovalDecisionOutput, ...]

    def accepted(self, slot: int) -> None:
        for output in self.outputs:
            output.accepted(slot)

    def rejected(self, slot: int) -> None:
        for output in self.outputs:
            output.rejected(slot)
