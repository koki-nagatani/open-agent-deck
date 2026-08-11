import fcntl
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from agent_console.adapters.service.macos_application import (
    activate_macos_application,
)

SESSION_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")


class CommandRunner(Protocol):
    def __call__(
        self,
        command: Sequence[str],
        *,
        check: bool,
        stdout: int | None = None,
        stderr: int,
        text: bool,
    ) -> subprocess.CompletedProcess[str]: ...


class ProcessSpawner(Protocol):
    def __call__(
        self,
        command: Sequence[str],
        *,
        stdin: int,
        stdout: int,
        stderr: int,
        start_new_session: bool,
    ) -> subprocess.Popen[bytes]: ...


@dataclass(slots=True)
class MacOSTerminalLauncher:
    opener: str = "/usr/bin/open"
    terminal_application: str = "Terminal"
    runner: CommandRunner = subprocess.run
    executable_finder: Callable[[str], str | None] = shutil.which
    temporary_parent: Path | None = None
    working_directory: Path = field(default_factory=Path.home)
    application_activator: Callable[[str], bool] = activate_macos_application

    def open_tmux(
        self,
        session: str,
        *,
        attach_target: str | None = None,
        status_command: Sequence[str] | None = None,
    ) -> None:
        if SESSION_NAME_PATTERN.fullmatch(session) is None:
            raise ValueError(
                "tmux session name may contain only letters, numbers, '_' and '-'"
            )
        tmux_executable = self.executable_finder("tmux")
        if tmux_executable is None:
            raise ValueError("tmux executable was not found")
        working_directory = _validated_working_directory(self.working_directory)
        target = session
        if status_command is not None:
            _prepare_status_window(
                self.runner,
                tmux_executable,
                session,
                status_command,
                os.environ.get("SHELL", "/bin/zsh"),
                working_directory,
            )
            target = f"{session}:status"

        parent = self.temporary_parent
        if parent is not None:
            parent.mkdir(parents=True, exist_ok=True)
        descriptor, launcher_name = tempfile.mkstemp(
            prefix="open-agent-deck-",
            suffix=".command",
            dir=parent,
            text=True,
        )
        launcher = Path(launcher_name)
        try:
            tmux_command = (
                [
                    tmux_executable,
                    "attach-session",
                    "-t",
                    attach_target or target,
                ]
                if status_command is not None or attach_target is not None
                else [
                    tmux_executable,
                    "new-session",
                    "-A",
                    "-s",
                    session,
                    "-c",
                    str(working_directory),
                ]
            )
            command = shlex.join(tmux_command)
            content = f'#!/bin/sh\nrm -f -- "$0"\nexec {command}\n'
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            launcher.chmod(0o700)
            self.runner(
                [self.opener, "-a", self.terminal_application, str(launcher)],
                check=True,
                stderr=subprocess.PIPE,
                text=True,
            )
            if not self.application_activator("com.apple.Terminal"):
                raise ValueError("macOS Terminal could not be activated")
        except FileNotFoundError as error:
            launcher.unlink(missing_ok=True)
            raise ValueError(
                f"macOS open executable was not found: {self.opener}"
            ) from error
        except subprocess.CalledProcessError as error:
            launcher.unlink(missing_ok=True)
            detail = error.stderr.strip() if error.stderr else "unknown macOS error"
            raise ValueError(f"Terminal could not be opened: {detail}") from error
        except BaseException:
            launcher.unlink(missing_ok=True)
            raise


@dataclass(slots=True)
class WezTermLauncher:
    spawner: ProcessSpawner = subprocess.Popen
    runner: CommandRunner = subprocess.run
    executable_finder: Callable[[str], str | None] = shutil.which
    working_directory: Path = field(default_factory=Path.home)
    application_activator: Callable[[str], bool] = activate_macos_application

    def open_tmux(
        self,
        session: str,
        *,
        attach_target: str | None = None,
        status_command: Sequence[str] | None = None,
    ) -> None:
        if SESSION_NAME_PATTERN.fullmatch(session) is None:
            raise ValueError(
                "tmux session name may contain only letters, numbers, '_' and '-'"
            )
        wezterm_executable = self.executable_finder("wezterm")
        if wezterm_executable is None:
            raise ValueError("WezTerm executable was not found")
        tmux_executable = self.executable_finder("tmux")
        if tmux_executable is None:
            raise ValueError("tmux executable was not found")
        working_directory = _validated_working_directory(self.working_directory)
        target = session
        if status_command is not None:
            _prepare_status_window(
                self.runner,
                tmux_executable,
                session,
                status_command,
                os.environ.get("SHELL", "/bin/zsh"),
                working_directory,
            )
            target = f"{session}:status"
        try:
            tmux_command = (
                [
                    tmux_executable,
                    "attach-session",
                    "-t",
                    attach_target or target,
                ]
                if status_command is not None or attach_target is not None
                else [
                    tmux_executable,
                    "new-session",
                    "-A",
                    "-s",
                    session,
                    "-c",
                    str(working_directory),
                ]
            )
            if attach_target is not None:
                spawned = self.runner(
                    [
                        wezterm_executable,
                        "cli",
                        "spawn",
                        "--new-window",
                        "--cwd",
                        str(working_directory),
                        "--",
                        *tmux_command,
                    ],
                    check=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                pane_id = spawned.stdout.strip() if spawned.stdout else ""
                if not pane_id.isdecimal():
                    raise ValueError(
                        f"WezTerm did not return a valid pane id: {pane_id!r}"
                    )
                self.runner(
                    [
                        wezterm_executable,
                        "cli",
                        "activate-pane",
                        "--pane-id",
                        pane_id,
                    ],
                    check=True,
                    stderr=subprocess.PIPE,
                    text=True,
                )
            else:
                self.spawner(
                    [wezterm_executable, "start", "--", *tmux_command],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            if not self.application_activator("com.github.wez.wezterm"):
                raise ValueError("WezTerm could not be activated")
        except (OSError, subprocess.CalledProcessError) as error:
            raise ValueError(
                f"WezTerm could not be opened with {wezterm_executable}: {error}"
            ) from error


def _prepare_status_window(
    runner: CommandRunner,
    tmux_executable: str,
    session: str,
    status_command: Sequence[str],
    shell: str,
    working_directory: Path,
) -> None:
    session_target = f"={session}"
    login_shell = shell if Path(shell).is_file() else "/bin/zsh"
    try:
        with _status_lock(session):
            exists = runner(
                [tmux_executable, "has-session", "-t", session_target],
                check=False,
                stderr=subprocess.PIPE,
                text=True,
            )
            if exists.returncode not in {0, 1}:
                detail = (
                    exists.stderr.strip() if exists.stderr else "unknown tmux error"
                )
                raise ValueError(f"tmux session check failed: {detail}")
            if exists.returncode == 1:
                runner(
                    [
                        tmux_executable,
                        "new-session",
                        "-d",
                        "-s",
                        session,
                        "-c",
                        str(working_directory),
                    ],
                    check=True,
                    stderr=subprocess.PIPE,
                    text=True,
                )
            window_command = (
                f"{shlex.join(status_command)}; exec {shlex.quote(login_shell)} -l"
            )
            windows = runner(
                [
                    tmux_executable,
                    "list-windows",
                    "-t",
                    session_target,
                    "-F",
                    "#{window_name}",
                ],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            if "status" in windows.stdout.splitlines():
                command = [
                    tmux_executable,
                    "respawn-window",
                    "-k",
                    "-t",
                    f"{session_target}:status",
                    "-c",
                    str(working_directory),
                    window_command,
                ]
            else:
                command = [
                    tmux_executable,
                    "new-window",
                    "-d",
                    "-t",
                    session_target,
                    "-n",
                    "status",
                    "-c",
                    str(working_directory),
                    window_command,
                ]
            runner(
                command,
                check=True,
                stderr=subprocess.PIPE,
                text=True,
            )
    except FileNotFoundError as error:
        raise ValueError(f"tmux executable was not found: {tmux_executable}") from error
    except subprocess.CalledProcessError as error:
        detail = error.stderr.strip() if error.stderr else "unknown tmux error"
        raise ValueError(
            f"tmux status window could not be prepared: {detail}"
        ) from error


def _validated_working_directory(directory: Path) -> Path:
    resolved = directory.expanduser().resolve()
    if not resolved.is_dir() or not os.access(resolved, os.R_OK | os.X_OK):
        raise ValueError(f"terminal working directory is not accessible: {resolved}")
    return resolved


@contextmanager
def _status_lock(session: str):
    lock_path = Path(tempfile.gettempdir()) / f"open-agent-deck-status-{session}.lock"
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_CLOEXEC", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(lock_path, flags, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)
