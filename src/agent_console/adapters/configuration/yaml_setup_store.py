import os
import tempfile
from pathlib import Path

import yaml


class YamlSetupConfigurationStore:
    def __init__(self, directory: Path) -> None:
        self._path = directory / "setup.yaml"

    def snapshot(self) -> bytes | None:
        try:
            return self._path.read_bytes()
        except FileNotFoundError:
            return None

    def write(
        self,
        *,
        terminal: str,
        default_provider: str,
        raw_hid_enabled: bool,
        raw_hid_device: object | None = None,
    ) -> None:
        raw_hid: dict[str, object] = {"enabled": raw_hid_enabled}
        if raw_hid_device is not None:
            raw_hid.update(
                {
                    "vendor_id": raw_hid_device.vendor_id,
                    "product_id": raw_hid_device.product_id,
                    "usage_page": raw_hid_device.usage_page,
                    "usage_id": raw_hid_device.usage_id,
                    "serial_number": raw_hid_device.serial_number,
                }
            )
        content = yaml.safe_dump(
            {
                "terminal": {"application": terminal},
                "agent": {"default_provider": default_provider},
                "device": {"raw_hid": raw_hid},
            },
            default_flow_style=False,
            sort_keys=False,
            allow_unicode=True,
        )
        self._atomic_write(content.encode("utf-8"))

    def restore(self, snapshot: bytes | None) -> None:
        if snapshot is None:
            self._path.unlink(missing_ok=True)
            return
        self._atomic_write(snapshot)

    def _atomic_write(self, content: bytes) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{self._path.name}.",
            dir=self._path.parent,
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self._path)
        finally:
            temporary.unlink(missing_ok=True)
