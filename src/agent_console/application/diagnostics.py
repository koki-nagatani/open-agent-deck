from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol


class DiagnosticStatus(StrEnum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"


@dataclass(frozen=True, slots=True)
class DiagnosticCheck:
    name: str
    status: DiagnosticStatus
    detail: str
    remedy: str | None = None


class DiagnosticProbe(Protocol):
    def inspect(
        self,
        configuration_directory: Path,
        executable: Path,
    ) -> tuple[DiagnosticCheck, ...]: ...


@dataclass(slots=True)
class Doctor:
    probe: DiagnosticProbe

    def run(
        self,
        configuration_directory: Path,
        executable: Path,
    ) -> tuple[DiagnosticCheck, ...]:
        return self.probe.inspect(configuration_directory, executable)
