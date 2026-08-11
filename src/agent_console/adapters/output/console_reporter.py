from dataclasses import dataclass
from typing import TextIO


@dataclass(slots=True)
class ConsoleBridgeReporter:
    stream: TextIO
    input_hint: str = "Enter one key per line; press Ctrl-D to stop."

    def started(self) -> None:
        print(f"Bridge started. {self.input_hint}", file=self.stream)

    def rejected(self, key: str, error: ValueError) -> None:
        print(f"Rejected {key!r}: {error}", file=self.stream)

    def stopped(self) -> None:
        print("Bridge stopped.", file=self.stream)
