import os
import re
import shlex
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from agent_console.adapters.service.macos_application import (
    activate_macos_application,
)
from agent_console.application.ports.terminal_launcher import TerminalLauncher
from agent_console.domain.agent import AgentProvider

SESSION_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
CLIENT_FIELD_SEPARATOR = "|"


class NoAttachedTmuxClientError(ValueError):
    pass


class CommandRunner(Protocol):
    def __call__(
        self,
        command: Sequence[str],
        *,
        check: bool,
        stderr: int,
        stdout: int | None,
        text: bool,
    ) -> subprocess.CompletedProcess[str]: ...


@dataclass(slots=True)
class TmuxSessionAdapter:
    executable: str = "tmux"
    environment: Mapping[str, str] = field(default_factory=lambda: os.environ)
    runner: CommandRunner = subprocess.run
    application_activator: Callable[[str], bool] = activate_macos_application
    attach_outside_tmux: bool = True
    terminal_window_name: str = "terminal"
    terminal_application: str | None = None
    terminal_launcher: TerminalLauncher | None = None
    diff_command: str = "git diff"
    diff_lesskey_content: str = r"#command;\e quit"
    _client_target: str | None = field(init=False, default=None)
    executable_finder: Callable[[str], str | None] = shutil.which

    def __post_init__(self) -> None:
        if not self.attach_outside_tmux and self.environment.get("TMUX"):
            result = self._run(
                [self.executable, "display-message", "-p", "#{client_name}"],
                capture_stdout=True,
            )
            client_name = result.stdout.strip() if result.stdout else ""
            if not client_name:
                raise ValueError("tmux could not resolve the launching client")
            self._client_target = client_name

    def focus(self, tmux_session: str) -> None:
        if not tmux_session.strip():
            raise ValueError("tmux session name must not be empty")

        target = f"={tmux_session}"
        self._ensure_session_exists(target, tmux_session)
        try:
            self._focus_target(target)
        except NoAttachedTmuxClientError:
            if self.terminal_launcher is None:
                raise
            self.terminal_launcher.open_tmux(
                tmux_session,
                attach_target=f"{tmux_session}:^",
            )

    def create(
        self,
        session: str,
        working_directory: Path,
        provider: AgentProvider,
        slot: int,
    ) -> None:
        self.validate_create(session, provider, slot)
        if not working_directory.is_dir():
            raise ValueError(f"working directory does not exist: {working_directory}")
        provider_executable = self.executable_finder(provider.value)
        assert provider_executable is not None
        target = f"={session}"
        self._run(
            [
                self.executable,
                "new-session",
                "-d",
                "-s",
                session,
                "-n",
                "agent",
                "-c",
                str(working_directory),
                shlex.join(
                    [
                        "/usr/bin/env",
                        f"AGENT_DECK_SLOT={slot}",
                        provider_executable,
                    ]
                ),
            ]
        )
        created = self._run(
            [self.executable, "has-session", "-t", target],
            check=False,
        )
        if created.returncode != 0:
            detail = created.stderr.strip() if created.stderr else "session exited"
            raise ValueError(
                f"provider did not remain running in tmux session {session!r}: {detail}"
            )

    def validate_create(self, session: str, provider: AgentProvider, slot: int) -> None:
        self._validate_session_name(session)
        if not 1 <= slot <= 5:
            raise ValueError("agent slot must be between 1 and 5")
        if self.executable_finder(provider.value) is None:
            raise ValueError(f"provider executable was not found: {provider.value}")
        result = self._run(
            [self.executable, "has-session", "-t", f"={session}"],
            check=False,
        )
        if result.returncode == 0:
            raise ValueError(f"tmux session already exists: {session}")
        if result.returncode != 1:
            detail = result.stderr.strip() if result.stderr else "unknown tmux error"
            raise ValueError(f"tmux session status failed for {session!r}: {detail}")

    def exists(self, session: str) -> bool:
        self._validate_session_name(session)
        result = self._run(
            [self.executable, "has-session", "-t", f"={session}"],
            check=False,
        )
        if result.returncode not in (0, 1):
            detail = result.stderr.strip() if result.stderr else "unknown tmux error"
            raise ValueError(f"tmux session status failed for {session!r}: {detail}")
        return result.returncode == 0

    def stop(self, session: str) -> None:
        self._validate_session_name(session)
        self._run([self.executable, "kill-session", "-t", f"={session}"])

    @staticmethod
    def _validate_session_name(session: str) -> None:
        if not session.strip():
            raise ValueError("tmux session name must not be empty")
        if SESSION_NAME_PATTERN.fullmatch(session) is None:
            raise ValueError(
                "tmux session name may contain only letters, numbers, '_' and '-'"
            )

    def open_terminal(self, tmux_session: str, working_directory: Path) -> None:
        if not tmux_session.strip():
            raise ValueError("tmux session name must not be empty")
        if not self.terminal_window_name.strip():
            raise ValueError("tmux terminal window name must not be empty")

        target = f"={tmux_session}"
        self._ensure_session_exists(target, tmux_session)
        client_target = (
            self._resolve_client_target() if not self.attach_outside_tmux else None
        )
        self._run(
            [
                self.executable,
                "new-window",
                "-d",
                "-S",
                "-n",
                self.terminal_window_name,
                "-c",
                str(working_directory),
                "-t",
                f"{target}:",
            ]
        )
        window_target = f"={tmux_session}:{self.terminal_window_name}"
        self._focus_target(window_target, client_target=client_target)

    def show_agent(self, tmux_session: str) -> None:
        if not tmux_session.strip():
            raise ValueError("tmux session name must not be empty")

        target = f"={tmux_session}"
        self._ensure_session_exists(target, tmux_session)
        self._focus_target(f"{target}:^")

    def show_diff(self, working_directory: Path) -> None:
        if self.attach_outside_tmux:
            raise ValueError(
                "tmux diff output requires the persistent bridge inside tmux"
            )
        client_target = self._resolve_client_target()
        self._run(
            [
                self.executable,
                "display-popup",
                "-EE",
                "-c",
                client_target,
                "-e",
                f"LESSKEY_CONTENT={self.diff_lesskey_content}",
                "-d",
                str(working_directory),
                "-w",
                "90%",
                "-h",
                "90%",
                "-T",
                "Agent Diff",
                self.diff_command,
            ]
        )

    def set_navigation_mode(self, tmux_session: str, enabled: bool) -> None:
        del enabled
        self._ensure_session_exists(f"={tmux_session}", tmux_session)

    def accept_permission(self, tmux_session: str, provider: AgentProvider) -> None:
        key = "y" if provider is AgentProvider.CODEX else "Enter"
        self._send_agent_key(tmux_session, key)

    def reject_permission(self, tmux_session: str, provider: AgentProvider) -> None:
        del provider
        self._send_agent_key(tmux_session, "Escape")

    def confirm_navigation(self, tmux_session: str) -> None:
        self._send_agent_key(tmux_session, "Enter")

    def cancel_navigation(self, tmux_session: str) -> None:
        self._send_agent_key(tmux_session, "Escape")

    def activate_terminal(self) -> None:
        if self.terminal_application is None:
            return
        bundle_identifier = (
            "com.github.wez.wezterm"
            if self.terminal_application == "wezterm"
            else "com.apple.Terminal"
        )
        if not self.application_activator(bundle_identifier):
            raise ValueError(
                f"terminal application could not be activated: {bundle_identifier}"
            )

    def open_model_selector(self, tmux_session: str, provider: AgentProvider) -> None:
        if provider is AgentProvider.CODEX:
            self._send_agent_command(
                tmux_session,
                "/model",
                prefix_keys=("C-u",),
                submit_keys=("Enter",),
            )
        else:
            self._send_agent_command(tmux_session, "/model")

    def open_reasoning_selector(
        self, tmux_session: str, provider: AgentProvider
    ) -> None:
        if provider is AgentProvider.CODEX:
            self._send_agent_command(
                tmux_session,
                "/model",
                prefix_keys=("C-u",),
                submit_keys=("Enter", "Enter"),
            )
        else:
            self._send_agent_command(tmux_session, "/effort")

    def _send_agent_command(
        self,
        tmux_session: str,
        command: str,
        *,
        prefix_keys: tuple[str, ...] = (),
        submit_keys: tuple[str, ...] = ("Enter",),
        follow_up_keys: tuple[str, ...] = (),
    ) -> None:
        target = f"={tmux_session}"
        self._ensure_session_exists(target, tmux_session)
        send_target = f"{target}:^"
        if not self.attach_outside_tmux:
            send_target = self._ensure_agent_visible(tmux_session)
        for key in prefix_keys:
            self._run([self.executable, "send-keys", "-t", send_target, key])
        self._run([self.executable, "send-keys", "-t", send_target, "-l", command])
        for key in submit_keys:
            self._run([self.executable, "send-keys", "-t", send_target, key])
        for key in follow_up_keys:
            self._run([self.executable, "send-keys", "-t", send_target, key])

    def _send_agent_key(self, tmux_session: str, key: str) -> None:
        target = f"={tmux_session}"
        self._ensure_session_exists(target, tmux_session)
        send_target = f"{target}:^"
        if not self.attach_outside_tmux:
            send_target = self._ensure_agent_visible(tmux_session)
        self._run([self.executable, "send-keys", "-t", send_target, key])

    def _focus_target(self, target: str, *, client_target: str | None = None) -> None:
        if not self.attach_outside_tmux:
            command = [
                self.executable,
                "switch-client",
                "-c",
                client_target or self._resolve_client_target(),
                "-t",
                target,
            ]
        elif self.environment.get("TMUX"):
            command = [self.executable, "switch-client", "-t", target]
        else:
            command = [self.executable, "attach-session", "-t", target]
        self._run(command)

    def _resolve_client_target(self) -> str:
        if self._client_target is not None:
            return self._client_target
        return self._resolve_client()[0]

    def _resolve_client(self) -> tuple[str, str]:
        result = self._run(
            [
                self.executable,
                "list-clients",
                "-F",
                CLIENT_FIELD_SEPARATOR.join(
                    ("#{client_activity}", "#{client_name}", "#{pane_id}")
                ),
            ],
            capture_stdout=True,
        )
        candidates: list[tuple[int, str, str]] = []
        for line in (result.stdout or "").splitlines():
            fields = line.split(CLIENT_FIELD_SEPARATOR)
            if len(fields) != 3:
                continue
            activity, name, pane_id = fields
            if not name.strip() or not pane_id.strip():
                continue
            try:
                candidates.append((int(activity), name.strip(), pane_id.strip()))
            except ValueError:
                continue
        if self._client_target is not None:
            for _activity, name, pane_id in candidates:
                if name == self._client_target:
                    return name, pane_id
            raise ValueError(
                "the tmux client captured by the bridge is no longer attached"
            )
        if not candidates:
            raw_output = (result.stdout or "").strip()
            output_detail = (
                f"; unrecognized list-clients output: {raw_output!r}"
                if raw_output
                else ""
            )
            raise NoAttachedTmuxClientError(
                "tmux has no attached client; attach a terminal to any tmux "
                "session before using Focus, Diff, Agent, or Terminal"
                f"{output_detail}"
            )
        _activity, name, pane_id = max(candidates, key=lambda candidate: candidate[0])
        return name, pane_id

    def _ensure_agent_visible(self, tmux_session: str) -> str:
        _client_name, visible_pane = self._resolve_client()
        result = self._run(
            [
                self.executable,
                "display-message",
                "-p",
                "-t",
                f"={tmux_session}:^",
                "#{pane_id}",
            ],
            capture_stdout=True,
        )
        agent_pane = result.stdout.strip() if result.stdout else ""
        if not agent_pane or visible_pane != agent_pane:
            raise ValueError(
                f"agent {tmux_session!r} is not visible in the active tmux client; "
                "use Focus or Agent before sending a decision"
            )
        return agent_pane

    def _ensure_session_exists(self, target: str, display_name: str) -> None:
        result = self._run(
            [self.executable, "has-session", "-t", target],
            check=False,
        )
        if result.returncode != 0:
            detail = result.stderr.strip() if result.stderr else "unknown tmux error"
            raise ValueError(
                f"tmux session check failed for {display_name!r}: {detail}"
            )

    def _run(
        self,
        command: Sequence[str],
        *,
        check: bool = True,
        capture_stdout: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        try:
            return self.runner(
                command,
                check=check,
                stderr=subprocess.PIPE,
                stdout=subprocess.PIPE if capture_stdout else None,
                text=True,
            )
        except FileNotFoundError as error:
            raise ValueError(
                f"tmux executable was not found: {self.executable}"
            ) from error
        except subprocess.CalledProcessError as error:
            detail = error.stderr.strip() if error.stderr else "unknown tmux error"
            raise ValueError(f"tmux command failed: {detail}") from error
