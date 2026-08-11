from collections.abc import Sequence
from typing import Protocol


class TerminalLauncher(Protocol):
    def open_tmux(
        self,
        session: str,
        *,
        attach_target: str | None = None,
        status_command: Sequence[str] | None = None,
    ) -> None: ...
