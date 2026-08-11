from typing import Protocol


class ApprovalDecisionOutput(Protocol):
    def accepted(self, slot: int) -> None: ...

    def rejected(self, slot: int) -> None: ...
