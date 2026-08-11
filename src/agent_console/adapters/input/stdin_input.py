from collections.abc import Iterator
from dataclasses import dataclass
from typing import TextIO


@dataclass(slots=True)
class StdinConsoleInput:
    stream: TextIO

    def read_keys(self) -> Iterator[str]:
        for line in self.stream:
            key = line.strip()
            if key:
                yield key
