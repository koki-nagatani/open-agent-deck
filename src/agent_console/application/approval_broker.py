from dataclasses import dataclass, field
from enum import StrEnum
from threading import Condition
from time import monotonic


class ApprovalDecision(StrEnum):
    ALLOW = "allow"
    DENY = "deny"


@dataclass(slots=True)
class _PendingApproval:
    decision: ApprovalDecision | None = None
    cancelled: bool = False


@dataclass(slots=True)
class ApprovalBroker:
    _condition: Condition = field(default_factory=Condition, repr=False)
    _pending: dict[int, list[_PendingApproval]] = field(
        default_factory=dict, repr=False
    )
    _closed: bool = field(default=False, repr=False)

    def request(self, slot: int, *, timeout: float) -> ApprovalDecision | None:
        if timeout <= 0:
            raise ValueError("approval timeout must be positive")
        pending = _PendingApproval()
        deadline = monotonic() + timeout
        with self._condition:
            if self._closed:
                return None
            self._pending.setdefault(slot, []).append(pending)
            try:
                while pending.decision is None and not pending.cancelled:
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        return None
                    self._condition.wait(remaining)
                return pending.decision
            finally:
                queue = self._pending.get(slot, [])
                if pending in queue:
                    queue.remove(pending)
                if not queue:
                    self._pending.pop(slot, None)

    def resolve(self, slot: int, decision: ApprovalDecision) -> None:
        with self._condition:
            queue = self._pending.get(slot)
            if not queue:
                raise ValueError(f"agent slot {slot} has no pending approval request")
            pending = queue.pop(0)
            if not queue:
                self._pending.pop(slot, None)
            pending.decision = decision
            self._condition.notify_all()

    def has_pending(self, slot: int) -> bool:
        with self._condition:
            return bool(self._pending.get(slot))

    def close(self) -> None:
        with self._condition:
            self._closed = True
            pending = [item for queue in self._pending.values() for item in queue]
            self._pending.clear()
            for item in pending:
                item.cancelled = True
            self._condition.notify_all()

    def reopen(self) -> None:
        with self._condition:
            if self._pending:
                raise ValueError("cannot reopen approval broker with pending requests")
            self._closed = False
