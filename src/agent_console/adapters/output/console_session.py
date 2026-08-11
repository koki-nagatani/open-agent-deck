import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from agent_console.domain.agent import AgentProvider


@dataclass(slots=True)
class ConsoleSessionOutput:
    stream: TextIO = sys.stdout

    def focus(self, tmux_session: str) -> None:
        print(f"Focus requested: tmux {tmux_session}", file=self.stream)

    def show_agent(self, tmux_session: str) -> None:
        print(f"Agent requested: tmux {tmux_session}", file=self.stream)

    def open_terminal(self, tmux_session: str, working_directory: Path) -> None:
        print(
            f"Terminal requested: tmux {tmux_session} at {working_directory}",
            file=self.stream,
        )

    def show_diff(self, working_directory: Path) -> None:
        print(f"Diff requested at {working_directory}", file=self.stream)

    def set_navigation_mode(self, tmux_session: str, enabled: bool) -> None:
        state = "enabled" if enabled else "disabled"
        print(f"Navigation mode for tmux {tmux_session}: {state}", file=self.stream)

    def accept_permission(self, tmux_session: str, provider: AgentProvider) -> None:
        print(
            f"Visible permission accept requested: {provider.value} in tmux "
            f"{tmux_session}",
            file=self.stream,
        )

    def reject_permission(self, tmux_session: str, provider: AgentProvider) -> None:
        print(
            f"Visible permission reject requested: {provider.value} in tmux "
            f"{tmux_session}",
            file=self.stream,
        )

    def confirm_navigation(self, tmux_session: str) -> None:
        print(f"Navigation confirm requested: tmux {tmux_session}", file=self.stream)

    def cancel_navigation(self, tmux_session: str) -> None:
        print(f"Navigation back requested: tmux {tmux_session}", file=self.stream)

    def activate_terminal(self) -> None:
        print("Terminal activation requested", file=self.stream)

    def open_model_selector(self, tmux_session: str, provider: AgentProvider) -> None:
        print(
            f"Model selector requested: {provider.value} in tmux {tmux_session}",
            file=self.stream,
        )

    def open_reasoning_selector(
        self, tmux_session: str, provider: AgentProvider
    ) -> None:
        print(
            f"Reasoning selector requested: {provider.value} in tmux {tmux_session}",
            file=self.stream,
        )
