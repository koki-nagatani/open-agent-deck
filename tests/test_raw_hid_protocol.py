import unittest

from agent_console.adapters.device.raw_hid_protocol import (
    AckStatus,
    ActionFeedback,
    Capability,
    ControlProfile,
    DecisionMode,
    DisconnectedBehavior,
    DisplayMode,
    MessageType,
    RawHidProtocolError,
    ReportFlag,
    SemanticAction,
    decode_ack,
    decode_control_event,
    decode_info,
    decode_report,
    decode_state_snapshot,
    encode_action_feedback,
    encode_activate_control_profile,
    encode_control_profile,
    encode_decision_mode,
    encode_display_mode,
    encode_get_info,
    encode_report,
    encode_state_snapshot,
    qmk_keycode_for_name,
    semantic_action_for_name,
)
from agent_console.domain.agent import AgentState


class RawHidProtocolTest(unittest.TestCase):
    def test_get_info_matches_conformance_vector(self) -> None:
        report = encode_get_info(42)

        self.assertEqual(
            report.hex(),
            "4f4101012a000000000000000000000000000000000000000000000000000000",
        )

    def test_info_conformance_vector_decodes(self) -> None:
        report = decode_report(
            bytes.fromhex(
                "4f4101812a080000010002010500030000000000000000000000000000000000"
            )
        )

        info = decode_info(report)

        self.assertEqual(report.sequence, 42)
        self.assertEqual(info.protocol_minor, 1)
        self.assertEqual(info.firmware_version, (0, 2, 1))
        self.assertEqual(info.slot_count, 5)
        self.assertEqual(
            info.capabilities,
            Capability.STATE_SNAPSHOT | Capability.ACTION_FEEDBACK,
        )

    def test_state_snapshot_matches_conformance_vector_and_round_trips(self) -> None:
        states = (
            AgentState.OFF,
            AgentState.IDLE,
            AgentState.RUNNING,
            AgentState.NEEDS_APPROVAL,
            AgentState.COMPLETED,
        )

        encoded = encode_state_snapshot(43, 3, states)

        self.assertEqual(
            encoded.hex(),
            "4f4101102b060100030001020405000000000000000000000000000000000000",
        )
        report = decode_report(encoded)
        self.assertEqual(report.flags, ReportFlag.ACK_REQUIRED)
        self.assertEqual(
            decode_state_snapshot(report).states,
            states,
        )
        self.assertEqual(decode_state_snapshot(report).selected_slot, 3)

    def test_action_feedback_matches_conformance_vector(self) -> None:
        encoded = encode_action_feedback(44, ActionFeedback.ACCEPTED)

        self.assertEqual(
            encoded.hex(),
            "4f4101112c010100010000000000000000000000000000000000000000000000",
        )

    def test_action_feedback_rejects_unknown_value(self) -> None:
        with self.assertRaisesRegex(RawHidProtocolError, "unsupported"):
            encode_action_feedback(1, 3)  # type: ignore[arg-type]

    def test_standby_display_matches_conformance_vector(self) -> None:
        encoded = encode_display_mode(47, DisplayMode.STANDBY)

        self.assertEqual(
            encoded.hex(),
            "4f4101142f010100010000000000000000000000000000000000000000000000",
        )

    def test_navigation_decision_mode_matches_conformance_vector(self) -> None:
        encoded = encode_decision_mode(48, DecisionMode.NAVIGATION)

        self.assertEqual(
            encoded.hex(),
            "4f41011530010100010000000000000000000000000000000000000000000000",
        )

    def test_control_profile_matches_conformance_vector(self) -> None:
        profile = ControlProfile(
            profile_id=6,
            qmk_keycode=qmk_keycode_for_name("F20"),
            action=SemanticAction.APPROVAL_ACCEPT,
            disconnected_behavior=DisconnectedBehavior.NO_OP,
            led_index=17,
            available_color=(0, 255, 0),
            feedback_color=(18, 171, 52),
            feedback_duration_ms=450,
        )

        encoded = encode_control_profile(45, 7, profile)

        self.assertEqual(
            encoded.hex(),
            "4f4101122d0f010007066f0010011100ff0012ab34c201000000000000000000",
        )

    def test_control_activation_and_event_vectors(self) -> None:
        activation = encode_activate_control_profile(46, 7, 7, 3000)
        event = decode_control_event(
            decode_report(
                bytes.fromhex(
                    "4f4101206303000010012a000000000000000000000000000000000000000000"
                )
            )
        )

        self.assertEqual(
            activation.hex(),
            "4f4101132e0401000707b80b0000000000000000000000000000000000000000",
        )
        self.assertEqual(event.action, SemanticAction.APPROVAL_ACCEPT)
        self.assertTrue(event.pressed)
        self.assertEqual(event.event_sequence, 42)
        self.assertEqual(
            semantic_action_for_name("agent.select.3"),
            SemanticAction.SELECT_AGENT_3,
        )
        self.assertEqual(
            semantic_action_for_name("decision.mode.toggle"),
            SemanticAction.DECISION_MODE_TOGGLE,
        )

    def test_ack_conformance_vector_decodes(self) -> None:
        report = decode_report(
            bytes.fromhex(
                "4f41017f2b020000100000000000000000000000000000000000000000000000"
            )
        )

        acknowledgement = decode_ack(report)

        self.assertEqual(report.sequence, 43)
        self.assertEqual(
            acknowledgement.request_type,
            MessageType.SET_STATE_SNAPSHOT,
        )
        self.assertEqual(acknowledgement.status, AckStatus.SUCCESS)

    def test_all_domain_states_round_trip(self) -> None:
        states = tuple(AgentState)

        for state in states:
            snapshot = (state,) * 5
            decoded = decode_state_snapshot(
                decode_report(encode_state_snapshot(1, None, snapshot))
            )
            self.assertEqual(decoded.states, snapshot)

    def test_encoder_rejects_invalid_snapshot(self) -> None:
        with self.assertRaisesRegex(RawHidProtocolError, "exactly five"):
            encode_state_snapshot(1, None, (AgentState.OFF,))
        with self.assertRaisesRegex(RawHidProtocolError, "between 1 and 5"):
            encode_state_snapshot(1, 6, (AgentState.OFF,) * 5)

    def test_report_boundaries_are_validated(self) -> None:
        with self.assertRaisesRegex(RawHidProtocolError, "exactly 32"):
            decode_report(bytes(31))
        with self.assertRaisesRegex(RawHidProtocolError, "invalid magic"):
            decode_report(bytes(32))
        with self.assertRaisesRegex(RawHidProtocolError, "unsupported protocol"):
            invalid_major = bytearray(encode_get_info(1))
            invalid_major[2] = 2
            decode_report(bytes(invalid_major))
        with self.assertRaisesRegex(RawHidProtocolError, "exceeds 24"):
            invalid_length = bytearray(encode_get_info(1))
            invalid_length[5] = 25
            decode_report(bytes(invalid_length))

    def test_encoder_rejects_values_outside_one_byte(self) -> None:
        for keyword, value in (
            ("message_type", 256),
            ("sequence", -1),
            ("flags", 256),
        ):
            arguments = {"message_type": 1, "sequence": 1, "flags": 0}
            arguments[keyword] = value
            with self.assertRaises(RawHidProtocolError):
                encode_report(**arguments)

    def test_message_specific_decoders_reject_wrong_shape(self) -> None:
        get_info = decode_report(encode_get_info(1))
        with self.assertRaisesRegex(RawHidProtocolError, "expected INFO"):
            decode_info(get_info)

        malformed_ack = decode_report(encode_report(MessageType.ACK, 1, b"\x10"))
        with self.assertRaisesRegex(RawHidProtocolError, "must be 2 bytes"):
            decode_ack(malformed_ack)

    def test_snapshot_decoder_validates_untrusted_values(self) -> None:
        valid_payload = b"\x03\x00\x01\x02\x04\x05"
        cases = (
            (
                "must require an ACK",
                encode_report(MessageType.SET_STATE_SNAPSHOT, 1, valid_payload),
            ),
            (
                "invalid selected slot",
                encode_report(
                    MessageType.SET_STATE_SNAPSHOT,
                    1,
                    b"\x06\x00\x01\x02\x04\x05",
                    flags=ReportFlag.ACK_REQUIRED,
                ),
            ),
            (
                "invalid Agent state",
                encode_report(
                    MessageType.SET_STATE_SNAPSHOT,
                    1,
                    b"\x03\x00\x01\x08\x04\x05",
                    flags=ReportFlag.ACK_REQUIRED,
                ),
            ),
            (
                "must be 6 bytes",
                encode_report(
                    MessageType.SET_STATE_SNAPSHOT,
                    1,
                    valid_payload[:-1],
                    flags=ReportFlag.ACK_REQUIRED,
                ),
            ),
        )

        for message, encoded in cases:
            with (
                self.subTest(message=message),
                self.assertRaisesRegex(RawHidProtocolError, message),
            ):
                decode_state_snapshot(decode_report(encoded))

    def test_snapshot_decoder_allows_unknown_flags_with_required_ack(self) -> None:
        encoded = encode_report(
            MessageType.SET_STATE_SNAPSHOT,
            1,
            b"\x03\x00\x01\x02\x04\x05",
            flags=ReportFlag.ACK_REQUIRED | 0x80,
        )

        snapshot = decode_state_snapshot(decode_report(encoded))

        self.assertEqual(snapshot.selected_slot, 3)

    def test_ack_decoder_rejects_unknown_and_reserved_statuses(self) -> None:
        for status in (0x01, 0x06, 0xFF):
            with self.subTest(status=status):
                report = decode_report(
                    encode_report(MessageType.ACK, 1, bytes((0x10, status)))
                )
                with self.assertRaisesRegex(RawHidProtocolError, "invalid ACK status"):
                    decode_ack(report)

    def test_info_decoder_preserves_unknown_capabilities(self) -> None:
        report = decode_report(
            encode_report(
                MessageType.INFO,
                1,
                b"\x00\x00\x01\x00\x05\x00\x01\x80",
            )
        )

        info = decode_info(report)

        self.assertEqual(int(info.capabilities), 0x8001)
        self.assertTrue(info.capabilities & Capability.STATE_SNAPSHOT)


if __name__ == "__main__":
    unittest.main()
