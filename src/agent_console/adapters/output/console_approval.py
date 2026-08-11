import sys
from dataclasses import dataclass
from typing import TextIO


@dataclass(slots=True)
class ConsoleApprovalDecisionOutput:
    stream: TextIO = sys.stdout

    def accepted(self, slot: int) -> None:
        print(f"Approval decision for agent {slot}: accepted", file=self.stream)

    def rejected(self, slot: int) -> None:
        print(f"Approval decision for agent {slot}: rejected", file=self.stream)
