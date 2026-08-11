import os
import plistlib
import subprocess
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from time import sleep

from agent_console.adapters.configuration.config_store import (
    CONFIG_DIRECTORY_ENVIRONMENT_VARIABLE,
    is_complete_configuration,
)

SERVICE_LABEL = "com.openagentdeck.bridge"


@dataclass(slots=True)
class LaunchdServiceAdapter:
    executable: Path
    home: Path = field(default_factory=Path.home)
    environment: Mapping[str, str] = field(default_factory=lambda: os.environ)
    uid: int = field(default_factory=os.getuid)
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
    sleeper: Callable[[float], None] = sleep
    label: str = SERVICE_LABEL

    @property
    def plist_path(self) -> Path:
        return self.home / "Library" / "LaunchAgents" / f"{self.label}.plist"

    @property
    def log_directory(self) -> Path:
        return self.home / "Library" / "Logs" / "Open Agent Deck"

    @property
    def stdout_path(self) -> Path:
        return self.log_directory / "bridge.log"

    @property
    def stderr_path(self) -> Path:
        return self.log_directory / "bridge.error.log"

    @property
    def service_target(self) -> str:
        return f"gui/{self.uid}/{self.label}"

    @property
    def domain_target(self) -> str:
        return f"gui/{self.uid}"

    def install(
        self,
        configuration_directory: Path,
        *,
        hook_port: int,
        force: bool = False,
        start: bool = True,
    ) -> None:
        configuration_directory = configuration_directory.expanduser().resolve()
        if not is_complete_configuration(configuration_directory):
            raise ValueError(
                "service installation requires an initialized configuration; "
                "run: agent-console config init"
            )
        executable = self.executable.expanduser().resolve()
        if not executable.is_file():
            raise ValueError(f"agent-console executable does not exist: {executable}")
        if self.plist_path.exists() and not force:
            raise ValueError(
                "Open Agent Deck service is already installed; use --force to replace it"
            )

        self._bootout_if_loaded()
        self.plist_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_directory.mkdir(parents=True, exist_ok=True)
        payload = {
            "Label": self.label,
            "ProgramArguments": [
                str(executable),
                "start",
                "--config-dir",
                str(configuration_directory),
                "--input",
                "keyboard",
                "--session-output",
                "tmux",
                "--hook-port",
                str(hook_port),
            ],
            "EnvironmentVariables": {
                "PATH": self.environment.get("PATH", "/usr/bin:/bin"),
                "PYTHONUNBUFFERED": "1",
                CONFIG_DIRECTORY_ENVIRONMENT_VARIABLE: str(configuration_directory),
            },
            "KeepAlive": {"SuccessfulExit": False},
            "RunAtLoad": True,
            "ProcessType": "Interactive",
            "WorkingDirectory": str(self.home),
            "StandardOutPath": str(self.stdout_path),
            "StandardErrorPath": str(self.stderr_path),
        }
        self._write_plist(payload)
        if start:
            self._run(
                ["launchctl", "bootstrap", self.domain_target, str(self.plist_path)]
            )

    def start(self) -> None:
        self._require_installed()
        loaded, running = self._status()
        if running:
            raise ValueError("Open Agent Deck service is already running")
        if loaded:
            self._run(["launchctl", "kickstart", "-k", self.service_target])
        else:
            self._run(
                ["launchctl", "bootstrap", self.domain_target, str(self.plist_path)]
            )

    def stop(self) -> None:
        self._require_installed()
        self._bootout_if_loaded()

    def restart(self) -> None:
        self._require_installed()
        self._bootout_if_loaded()
        self._run(["launchctl", "bootstrap", self.domain_target, str(self.plist_path)])

    def uninstall(self) -> None:
        self._require_installed()
        self._bootout_if_loaded()
        self.plist_path.unlink()

    def is_running(self) -> bool:
        return self._status()[1]

    def _status(self) -> tuple[bool, bool]:
        result = self._run(
            ["launchctl", "print", self.service_target],
            check=False,
        )
        if result.returncode == 0:
            states = [
                line.split("=", 1)[1].strip()
                for line in result.stdout.splitlines()
                if line.strip().startswith("state =")
            ]
            if not states:
                raise ValueError("launchd status output did not include a job state")
            return True, states[0] == "running"
        detail = result.stderr.strip() or result.stdout.strip()
        if result.returncode == 113 and "Could not find service" in detail:
            return False, False
        raise ValueError(f"launchd status failed: {detail or 'unknown error'}")

    def _is_loaded(self) -> bool:
        result = self._run(["launchctl", "print", self.service_target], check=False)
        if result.returncode == 0:
            return True
        detail = result.stderr.strip() or result.stdout.strip()
        if result.returncode == 113 and "Could not find service" in detail:
            return False
        raise ValueError(f"launchd status failed: {detail or 'unknown error'}")

    def _bootout_if_loaded(self) -> None:
        if self._is_loaded():
            self._run(["launchctl", "bootout", self.service_target])
            for _attempt in range(20):
                if not self._is_loaded():
                    return
                self.sleeper(0.1)
            raise ValueError("launchd service did not stop within 2 seconds")

    def _require_installed(self) -> None:
        if not self.plist_path.is_file():
            raise ValueError(
                "Open Agent Deck service is not installed; run: "
                "agent-console service install"
            )

    def _write_plist(self, payload: dict[str, object]) -> None:
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{self.label}.",
            suffix=".tmp",
            dir=self.plist_path.parent,
        )
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                plistlib.dump(payload, stream, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
            temporary_path.chmod(0o644)
            os.replace(temporary_path, self.plist_path)
        finally:
            if temporary_path.exists():
                temporary_path.unlink()

    def _run(
        self,
        command: Sequence[str],
        *,
        check: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        try:
            result = self.runner(
                command,
                check=False,
                capture_output=True,
                text=True,
            )
        except FileNotFoundError as error:
            raise ValueError("launchctl executable was not found") from error
        if check and result.returncode != 0:
            detail = result.stderr.strip() or result.stdout.strip() or "unknown error"
            raise ValueError(f"launchd command failed: {detail}")
        return result
