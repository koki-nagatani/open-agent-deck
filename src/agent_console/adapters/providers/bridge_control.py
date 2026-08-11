import hashlib
from dataclasses import dataclass
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

CONTROL_HEADER = "X-Open-Agent-Deck-Control"
CONFIGURATION_HEADER = "X-Open-Agent-Deck-Configuration"


def configuration_identity(directory: Path) -> str:
    return hashlib.sha256(str(directory.resolve()).encode()).hexdigest()


@dataclass(slots=True)
class BridgeControlClient:
    port: int = 8765
    timeout_seconds: float = 1.0

    def health(self) -> bool:
        return self._post("/control/health")

    def clear_selection(self) -> bool:
        return self._post("/control/selection/clear")

    def reload_configuration(self, configuration_directory: Path) -> bool:
        return self._post(
            "/control/configuration/reload",
            configuration_directory=configuration_directory,
        )

    def _post(self, path: str, *, configuration_directory: Path | None = None) -> bool:
        headers = {CONTROL_HEADER: "1"}
        if configuration_directory is not None:
            headers[CONFIGURATION_HEADER] = configuration_identity(
                configuration_directory
            )
        request = Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=b"",
            headers=headers,
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                return response.status == 204
        except (OSError, URLError):
            return False
