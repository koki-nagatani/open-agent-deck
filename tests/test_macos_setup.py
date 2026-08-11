import unittest
from unittest.mock import Mock

from agent_console.adapters.service.macos_setup import MacOSSetupAssistant


class Backend:
    @staticmethod
    def enumerate(vendor_id: int, product_id: int):
        if (vendor_id, product_id) != (0, 0):
            raise AssertionError("setup discovery must enumerate all HID devices")
        return (
            {
                "manufacturer_string": "Open Agent Deck",
                "product_string": "Handyman v2",
                "vendor_id": 0x8884,
                "product_id": 0x0908,
                "usage_page": 0xFF60,
                "usage": 0x0061,
                "serial_number": "deck-1",
            },
            {
                "product_string": "Ordinary keyboard",
                "vendor_id": 1,
                "product_id": 2,
                "usage_page": 1,
                "usage": 6,
            },
        )


class MacOSSetupAssistantTest(unittest.TestCase):
    def test_discovers_only_compatible_raw_hid_interfaces(self) -> None:
        assistant = MacOSSetupAssistant(hid_backend_factory=Backend)

        devices = assistant.discover_raw_hid_devices()

        self.assertEqual(len(devices), 1)
        self.assertEqual(devices[0].name, "Open Agent Deck Handyman v2")
        self.assertEqual(devices[0].vendor_id, 0x8884)
        self.assertEqual(devices[0].serial_number, "deck-1")

    def test_sanitizes_untrusted_device_display_text(self) -> None:
        class MaliciousBackend:
            @staticmethod
            def enumerate(vendor_id: int, product_id: int):
                del vendor_id, product_id
                return (
                    {
                        "manufacturer_string": "Deck\n2. Fake",
                        "product_string": "\x1b[31mHandyman",
                        "vendor_id": 0x8884,
                        "product_id": 0x0908,
                        "usage_page": 0xFF60,
                        "usage": 0x0061,
                        "serial_number": "serial\rspoof",
                    },
                )

        device = MacOSSetupAssistant(
            hid_backend_factory=MaliciousBackend
        ).discover_raw_hid_devices()[0]

        self.assertNotIn("\n", device.name)
        self.assertNotIn("\x1b", device.name)
        self.assertEqual(device.display_serial, "serial?spoof")

    def test_opens_the_accessibility_settings_pane(self) -> None:
        runner = Mock()
        assistant = MacOSSetupAssistant(runner=runner)

        assistant.open_accessibility_settings()

        runner.assert_called_once_with(
            [
                "/usr/bin/open",
                "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
            ],
            check=True,
        )
