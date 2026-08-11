import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from importlib import import_module
from typing import Any

from agent_console.adapters.device.raw_hid_transport import (
    DeviceIdentity,
    HidApiBackend,
    RawHidTransport,
)


@dataclass(frozen=True, slots=True)
class RawHidDeviceCandidate:
    name: str
    vendor_id: int
    product_id: int
    usage_page: int
    usage_id: int
    serial_number: str | None
    display_serial: str | None


@dataclass(slots=True)
class MacOSSetupAssistant:
    hid_backend_factory: Callable[[], Any] = HidApiBackend
    module_importer: Callable[[str], Any] = import_module
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
    transport_factory: Callable[[DeviceIdentity], Any] = RawHidTransport.connect

    def discover_raw_hid_devices(self) -> tuple[RawHidDeviceCandidate, ...]:
        descriptors = self.hid_backend_factory().enumerate(0, 0)
        candidates: list[RawHidDeviceCandidate] = []
        for descriptor in descriptors:
            candidate = self._candidate(descriptor)
            if candidate is not None:
                candidates.append(candidate)
        return tuple(candidates)

    @staticmethod
    def _candidate(
        descriptor: Mapping[str, object],
    ) -> RawHidDeviceCandidate | None:
        usage_page = descriptor.get("usage_page")
        usage_id = descriptor.get("usage")
        vendor_id = descriptor.get("vendor_id")
        product_id = descriptor.get("product_id")
        if (
            usage_page != 0xFF60
            or usage_id != 0x0061
            or isinstance(vendor_id, bool)
            or not isinstance(vendor_id, int)
            or isinstance(product_id, bool)
            or not isinstance(product_id, int)
        ):
            return None
        product = descriptor.get("product_string")
        manufacturer = descriptor.get("manufacturer_string")
        name_parts = [
            MacOSSetupAssistant._display_text(value)
            for value in (manufacturer, product)
            if isinstance(value, str) and value.strip()
        ]
        serial = descriptor.get("serial_number")
        serial_number = serial if isinstance(serial, str) and serial else None
        return RawHidDeviceCandidate(
            name=" ".join(name_parts) or "Compatible Raw HID device",
            vendor_id=vendor_id,
            product_id=product_id,
            usage_page=usage_page,
            usage_id=usage_id,
            serial_number=serial_number,
            display_serial=(
                MacOSSetupAssistant._display_text(serial_number)
                if serial_number
                else None
            ),
        )

    @staticmethod
    def _display_text(value: str) -> str:
        sanitized = "".join(
            character if character.isprintable() else "?" for character in value
        )
        return sanitized[:100]

    def verify_device(self, candidate: RawHidDeviceCandidate) -> None:
        transport = self.transport_factory(
            DeviceIdentity(
                vendor_id=candidate.vendor_id,
                product_id=candidate.product_id,
                usage_page=candidate.usage_page,
                usage_id=candidate.usage_id,
                serial_number=candidate.serial_number,
            )
        )
        try:
            transport.get_info()
        finally:
            transport.close()

    def accessibility_granted(self) -> bool:
        try:
            quartz = self.module_importer("Quartz")
            return bool(quartz.CGPreflightListenEventAccess())
        except (ImportError, AttributeError):
            return False

    def open_accessibility_settings(self) -> None:
        self.runner(
            [
                "/usr/bin/open",
                "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
            ],
            check=True,
        )
