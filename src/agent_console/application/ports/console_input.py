from collections.abc import Iterator
from typing import Protocol


class ConsoleInput(Protocol):
    def read_keys(self) -> Iterator[str]: ...
