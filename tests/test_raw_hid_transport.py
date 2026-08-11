import unittest
from collections.abc import Sequence

from agent_console.adapters.device.raw_hid_protocol import (
    ActionFeedback,
    Capability,
    ControlProfile,
    DisconnectedBehavior,
    MessageType,
    SemanticAction,
    StateSnapshot,
    encode_report,
)
from agent_console.adapters.device.raw_hid_transport import (
    DeviceIdentity,
    RawHidTransport,
    RawHidTransportError,
)
from agent_console.domain.agent import AgentState


class RecordingHandle:
    def __init__(
        self,
        responses: Sequence[bytes | Sequence[int]] = (),
        *,
        write_result: int | None = None,
        write_error: Exception | None = None,
        read_error: Exception | None = None,
    ) -> None:
        self.responses = list(responses)
        self.write_result = write_result
        self.write_error = write_error
        self.read_error = read_error
        self.writes: list[bytes] = []
        self.reads: list[tuple[int, int]] = []
        self.closed = False

    def write(self, data: bytes) -> int:
        if self.write_error is not None:
            raise self.write_error
        self.writes.append(data)
        return self.write_result if self.write_result is not None else len(data)

    def read(self, maximum_length: int, timeout_ms: int) -> Sequence[int]:
        if self.read_error is not None:
            raise self.read_error
        self.reads.append((maximum_length, timeout_ms))
        if not self.responses:
            return ()
        return self.responses.pop(0)

    def close(self) -> None:
        self.closed = True


class RecordingBackend:
    def __init__(
        self,
        descriptors: Sequence[dict[str, object]],
        *,
        enumerate_error: Exception | None = None,
        open_error: Exception | None = None,
    ) -> None:
        self.descriptors = descriptors
        self.enumerate_error = enumerate_error
        self.open_error = open_error
        self.handle = RecordingHandle()
        self.opened_paths: list[object] = []

    def enumerate(self, vendor_id: int, product_id: int):
        if self.enumerate_error is not None:
            raise self.enumerate_error
        return self.descriptors

    def open_path(self, path: object) -> RecordingHandle:
        if self.open_error is not None:
            raise self.open_error
        self.opened_paths.append(path)
        return self.handle


def descriptor(
    path: bytes,
    *,
    serial: str | None = "device-a",
    usage_page: int = 0xFF60,
    usage: int = 0x61,
) -> dict[str, object]:
    return {
        "path": path,
        "serial_number": serial,
        "usage_page": usage_page,
        "usage": usage,
    }


class RawHidTransportTest(unittest.TestCase):
    identity = DeviceIdentity(vendor_id=0x8884, product_id=0x0908)

    def test_connect_filters_raw_hid_interface(self) -> None:
        backend = RecordingBackend(
            [
                descriptor(b"keyboard", usage_page=0x01, usage=0x06),
                descriptor(b"raw-hid"),
            ]
        )

        transport = RawHidTransport.connect(self.identity, backend=backend)

        self.assertEqual(backend.opened_paths, [b"raw-hid"])
        transport.close()
        self.assertTrue(backend.handle.closed)

    def test_connect_requires_serial_for_ambiguous_devices(self) -> None:
        backend = RecordingBackend(
            [descriptor(b"first", serial="a"), descriptor(b"second", serial="b")]
        )

        with self.assertRaisesRegex(RawHidTransportError, "multiple"):
            RawHidTransport.connect(self.identity, backend=backend)

        selected = RawHidTransport.connect(
            DeviceIdentity(0x8884, 0x0908, serial_number="b"),
            backend=backend,
        )
        self.assertEqual(backend.opened_paths, [b"second"])
        selected.close()

    def test_connect_rejects_missing_device_and_path(self) -> None:
        with self.assertRaisesRegex(RawHidTransportError, "not found"):
            RawHidTransport.connect(self.identity, backend=RecordingBackend([]))
        with self.assertRaisesRegex(RawHidTransportError, "no usable path"):
            RawHidTransport.connect(
                self.identity,
                backend=RecordingBackend([descriptor(b"")]),
            )

    def test_connect_wraps_open_failure(self) -> None:
        open_error = OSError("open failed")
        with self.assertRaisesRegex(RawHidTransportError, "failed to open") as context:
            RawHidTransport.connect(
                self.identity,
                backend=RecordingBackend(
                    [descriptor(b"raw-hid")],
                    open_error=open_error,
                ),
            )
        self.assertIs(context.exception.__cause__, open_error)

    def test_get_info_writes_report_id_and_decodes_response(self) -> None:
        info_payload = b"\x00\x00\x01\x00\x05\x00\x01\x00"
        handle = RecordingHandle([encode_report(MessageType.INFO, 0, info_payload)])
        transport = RawHidTransport(handle)

        info = transport.get_info()

        self.assertEqual(handle.writes[0][0], 0)
        self.assertEqual(len(handle.writes[0]), 33)
        self.assertEqual(handle.reads, [(32, 500)])
        self.assertEqual(info.capabilities, Capability.STATE_SNAPSHOT)

    def test_snapshot_sends_complete_state_and_accepts_ack(self) -> None:
        handle = RecordingHandle(
            [
                encode_report(
                    MessageType.INFO,
                    0,
                    b"\x00\x00\x01\x00\x05\x00\x01\x00",
                ),
                encode_report(MessageType.ACK, 1, b"\x10\x00"),
            ]
        )
        transport = RawHidTransport(handle)
        snapshot = StateSnapshot(
            selected_slot=3,
            states=(
                AgentState.OFF,
                AgentState.IDLE,
                AgentState.RUNNING,
                AgentState.NEEDS_APPROVAL,
                AgentState.COMPLETED,
            ),
        )

        transport.get_info()
        transport.set_state_snapshot(snapshot)

        self.assertEqual(
            handle.writes[1][1:].hex(),
            "4f41011001060100030001020405000000000000000000000000000000000000",
        )

    def test_snapshot_requires_successful_handshake(self) -> None:
        snapshot = StateSnapshot(None, (AgentState.OFF,) * 5)

        with self.assertRaisesRegex(RawHidTransportError, "handshake"):
            RawHidTransport(RecordingHandle()).set_state_snapshot(snapshot)

    def test_action_feedback_requires_capability_and_accepts_ack(self) -> None:
        handle = RecordingHandle(
            [
                encode_report(
                    MessageType.INFO,
                    0,
                    b"\x01\x00\x02\x00\x05\x00\x03\x00",
                ),
                encode_report(MessageType.ACK, 1, b"\x11\x00"),
            ]
        )
        transport = RawHidTransport(handle)
        transport.get_info()

        transport.set_action_feedback(ActionFeedback.REJECTED)

        self.assertEqual(
            handle.writes[1][1:].hex(),
            "4f41011101010100020000000000000000000000000000000000000000000000",
        )

    def test_action_feedback_rejects_older_firmware_without_writing(self) -> None:
        handle = RecordingHandle(
            [
                encode_report(
                    MessageType.INFO,
                    0,
                    b"\x00\x00\x01\x00\x05\x00\x01\x00",
                )
            ]
        )
        transport = RawHidTransport(handle)
        transport.get_info()

        with self.assertRaisesRegex(RawHidTransportError, "action feedback"):
            transport.set_action_feedback(ActionFeedback.ACCEPTED)

        self.assertEqual(len(handle.writes), 1)

    def test_standby_display_uses_capability_command(self) -> None:
        handle = RecordingHandle(
            [
                encode_report(
                    MessageType.INFO,
                    0,
                    b"\x03\x00\x03\x01\x05\x00\x09\x00",
                ),
                encode_report(MessageType.ACK, 1, b"\x14\x00"),
            ]
        )
        transport = RawHidTransport(handle)
        transport.get_info()

        transport.set_standby_display()

        self.assertEqual(
            handle.writes[1][1:].hex(),
            "4f41011401010100010000000000000000000000000000000000000000000000",
        )

    def test_decision_mode_uses_capability_command(self) -> None:
        handle = RecordingHandle(
            [
                encode_report(
                    MessageType.INFO,
                    0,
                    b"\x05\x00\x03\x04\x05\x00\x1f\x00",
                ),
                encode_report(MessageType.ACK, 1, b"\x15\x00"),
            ]
        )
        transport = RawHidTransport(handle)
        transport.get_info()

        transport.set_decision_mode(True)

        self.assertEqual(
            handle.writes[1][1:].hex(),
            "4f41011501010100010000000000000000000000000000000000000000000000",
        )

    def test_standby_display_falls_back_to_all_off_snapshot(self) -> None:
        handle = RecordingHandle(
            [
                encode_report(
                    MessageType.INFO,
                    0,
                    b"\x02\x00\x03\x00\x05\x00\x01\x00",
                ),
                encode_report(MessageType.ACK, 1, b"\x10\x00"),
            ]
        )
        transport = RawHidTransport(handle)
        transport.get_info()

        transport.set_standby_display()

        self.assertEqual(handle.writes[1][4], MessageType.SET_STATE_SNAPSHOT)

    def test_installs_control_profile_and_preserves_event_before_ack(self) -> None:
        handle = RecordingHandle(
            [
                encode_report(
                    MessageType.INFO,
                    0,
                    b"\x02\x00\x03\x00\x05\x00\x07\x00",
                ),
                encode_report(MessageType.CONTROL_EVENT, 99, b"\x03\x01\x2a"),
                encode_report(MessageType.ACK, 1, b"\x12\x00"),
                encode_report(MessageType.ACK, 2, b"\x13\x00"),
            ]
        )
        transport = RawHidTransport(handle)
        profile = ControlProfile(
            0,
            0x6A,
            SemanticAction.SELECT_AGENT_3,
            DisconnectedBehavior.KEYBOARD,
            2,
            (0, 0, 0),
            (0, 0, 0),
            300,
        )

        transport.get_info()
        transport.set_control_profiles(1, (profile,), lease_ms=3000)
        event = transport.poll_control_event()

        self.assertEqual(event.action, SemanticAction.SELECT_AGENT_3)
        self.assertTrue(event.pressed)
        self.assertEqual([write[5] for write in handle.writes], [0, 1, 2])

    def test_timeout_retries_identical_request_then_closes(self) -> None:
        handle = RecordingHandle([(), (), ()])
        transport = RawHidTransport(handle)

        with self.assertRaisesRegex(RawHidTransportError, "timed out"):
            transport.get_info()

        self.assertEqual(len(handle.writes), 3)
        self.assertEqual(handle.writes[0], handle.writes[1])
        self.assertEqual(handle.writes[1], handle.writes[2])
        self.assertTrue(handle.closed)

    def test_unrelated_response_is_retried(self) -> None:
        handle = RecordingHandle(
            [
                encode_report(MessageType.INFO, 99, b"\x00" * 8),
                encode_report(
                    MessageType.INFO,
                    0,
                    b"\x00\x00\x01\x00\x05\x00\x01\x00",
                ),
            ]
        )
        transport = RawHidTransport(handle)

        transport.get_info()

        self.assertEqual(len(handle.writes), 1)

    def test_invalid_info_capabilities_are_rejected(self) -> None:
        handle = RecordingHandle(
            [
                encode_report(
                    MessageType.INFO,
                    0,
                    b"\x00\x00\x01\x00\x05\x00\x00\x00",
                )
            ]
        )

        transport = RawHidTransport(handle)
        with self.assertRaisesRegex(RawHidTransportError, "snapshots"):
            transport.get_info()
        self.assertTrue(handle.closed)

    def test_external_failures_are_wrapped_and_close_open_handles(self) -> None:
        enumeration_error = OSError("enumeration failed")
        with self.assertRaisesRegex(RawHidTransportError, "enumerate") as context:
            RawHidTransport.connect(
                self.identity,
                backend=RecordingBackend([], enumerate_error=enumeration_error),
            )
        self.assertIs(context.exception.__cause__, enumeration_error)

        for handle in (
            RecordingHandle(write_result=1),
            RecordingHandle(write_error=OSError("write failed")),
            RecordingHandle(read_error=OSError("read failed")),
        ):
            with self.subTest(handle=handle), self.assertRaises(RawHidTransportError):
                RawHidTransport(handle).get_info()
            self.assertTrue(handle.closed)

    def test_malformed_matching_response_is_wrapped_and_closes(self) -> None:
        handle = RecordingHandle([encode_report(MessageType.INFO, 0, b"\x00")])
        transport = RawHidTransport(handle)

        with self.assertRaisesRegex(RawHidTransportError, "invalid INFO") as context:
            transport.get_info()

        self.assertIsInstance(context.exception.__cause__, ValueError)
        self.assertTrue(handle.closed)

    def test_custom_attempt_count_is_reported(self) -> None:
        handle = RecordingHandle([(), ()])

        with self.assertRaisesRegex(RawHidTransportError, "after 2 attempts"):
            RawHidTransport(handle, attempts=2).get_info()

    def test_constructor_rejects_invalid_timing_configuration(self) -> None:
        for arguments in ({"timeout_ms": 0}, {"attempts": 0}):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                RawHidTransport(RecordingHandle(), **arguments)

    def test_snapshot_rejects_wrong_or_failed_ack_and_closes(self) -> None:
        snapshot = StateSnapshot(None, (AgentState.OFF,) * 5)
        cases = (
            (b"\x01\x00", "wrong request type"),
            (b"\x10\x05", "device_error"),
        )

        for ack_payload, message in cases:
            with self.subTest(message=message):
                handle = RecordingHandle(
                    [
                        encode_report(
                            MessageType.INFO,
                            0,
                            b"\x00\x00\x01\x00\x05\x00\x01\x00",
                        ),
                        encode_report(MessageType.ACK, 1, ack_payload),
                    ]
                )
                transport = RawHidTransport(handle)
                transport.get_info()

                with self.assertRaisesRegex(RawHidTransportError, message):
                    transport.set_state_snapshot(snapshot)
                self.assertTrue(handle.closed)

    def test_close_is_idempotent_and_closed_transport_rejects_io(self) -> None:
        handle = RecordingHandle()
        transport = RawHidTransport(handle)

        transport.close()
        transport.close()

        with self.assertRaisesRegex(RawHidTransportError, "closed"):
            transport.get_info()


if __name__ == "__main__":
    unittest.main()
