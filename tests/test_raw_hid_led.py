import time
import unittest
from threading import Event, Lock

from agent_console.adapters.device.raw_hid_protocol import (
    ActionFeedback,
    Capability,
    ControlEvent,
    ControlProfile,
    DeviceInfo,
    DisconnectedBehavior,
    SemanticAction,
)
from agent_console.adapters.device.raw_hid_transport import DeviceIdentity
from agent_console.adapters.output.raw_hid_led import RawHidLedOutput
from agent_console.domain.agent import AgentState


class RecordingTransport:
    def __init__(self, *, fail_snapshot: bool = False) -> None:
        self.snapshots = []
        self.closed = False
        self.handshakes = 0
        self.fail_snapshot = fail_snapshot
        self.feedback: list[ActionFeedback] = []
        self._lock = Lock()
        self.control_profiles = []
        self.control_events = []
        self.lease_renewals = 0
        self.standby_count = 0
        self.decision_modes: list[bool] = []

    def get_info(self):
        self.handshakes += 1
        return DeviceInfo(
            protocol_minor=1,
            firmware_version=(0, 2, 0),
            slot_count=5,
            capabilities=Capability.STATE_SNAPSHOT | Capability.ACTION_FEEDBACK,
        )

    def set_state_snapshot(self, snapshot):
        if self.fail_snapshot:
            self.fail_snapshot = False
            raise OSError("device removed")
        with self._lock:
            self.snapshots.append(snapshot)

    def set_standby_display(self):
        self.standby_count += 1

    def set_decision_mode(self, enabled):
        self.decision_modes.append(enabled)

    def close(self):
        self.closed = True

    def set_action_feedback(self, feedback):
        with self._lock:
            self.feedback.append(feedback)

    def snapshot_count(self):
        with self._lock:
            return len(self.snapshots)

    def feedback_count(self):
        with self._lock:
            return len(self.feedback)

    def set_control_profiles(self, generation, profiles, *, lease_ms):
        self.control_profiles = list(profiles)

    def renew_control_lease(self, generation, profile_count, *, lease_ms):
        self.lease_renewals += 1

    def poll_control_event(self, timeout_ms=50):
        return self.control_events.pop(0) if self.control_events else None


def wait_until(predicate, timeout=1.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.001)
    raise AssertionError("condition was not reached before timeout")


class RawHidLedOutputTest(unittest.TestCase):
    def test_bounds_semantic_events_drained_in_one_keyboard_cycle(self) -> None:
        output = RawHidLedOutput(
            DeviceIdentity(0x8884, 0x0908),
            transport_factory=RecordingTransport,
        )
        for _ in range(40):
            output._input.put("agent.select.1")

        first_cycle = list(output.drain_actions())
        second_cycle = list(output.drain_actions())

        self.assertEqual(len(first_cycle), 32)
        self.assertEqual(len(second_cycle), 8)

    def test_installs_profiles_and_yields_pressed_semantic_actions(self) -> None:
        class SemanticTransport(RecordingTransport):
            def get_info(self):
                return DeviceInfo(
                    protocol_minor=2,
                    firmware_version=(0, 3, 0),
                    slot_count=5,
                    capabilities=(
                        Capability.STATE_SNAPSHOT | Capability.SEMANTIC_CONTROLS
                    ),
                )

        transport = SemanticTransport()
        transport.control_events.extend(
            (
                ControlEvent(SemanticAction.SELECT_AGENT_3, True, 1),
                ControlEvent(SemanticAction.SELECT_AGENT_3, False, 2),
            )
        )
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
        output = RawHidLedOutput(
            DeviceIdentity(0x8884, 0x0908),
            transport_factory=lambda: transport,
            control_profiles=(profile,),
        )

        output.start()
        wait_until(lambda: not transport.control_events)
        output.close()

        self.assertEqual(transport.control_profiles, [profile])
        self.assertEqual(list(output.read_keys()), ["agent.select.3"])

    def test_sends_transient_accept_and_reject_feedback_while_connected(self) -> None:
        transport = RecordingTransport()
        output = RawHidLedOutput(
            DeviceIdentity(0x8884, 0x0908),
            transport_factory=lambda: transport,
        )
        output.start()
        wait_until(lambda: transport.snapshot_count() == 1)

        output.accepted(3)
        output.rejected(3)
        wait_until(lambda: transport.feedback_count() == 2)
        output.close()

        self.assertEqual(
            transport.feedback,
            [ActionFeedback.ACCEPTED, ActionFeedback.REJECTED],
        )

    def test_drops_feedback_emitted_before_connection(self) -> None:
        release = Event()

        class BlockingTransport(RecordingTransport):
            def get_info(self):
                assert release.wait(timeout=1)
                return super().get_info()

        transport = BlockingTransport()
        output = RawHidLedOutput(
            DeviceIdentity(0x8884, 0x0908),
            transport_factory=lambda: transport,
        )
        output.start()
        output.accepted(3)
        release.set()
        wait_until(lambda: transport.snapshot_count() == 1)
        output.close()

        self.assertEqual(transport.feedback, [])

    def test_sends_initial_and_complete_updated_snapshots(self) -> None:
        transport = RecordingTransport()
        output = RawHidLedOutput(
            DeviceIdentity(0x8884, 0x0908),
            transport_factory=lambda: transport,
        )
        output.start()
        wait_until(lambda: transport.snapshot_count() == 1)

        output.set_selected_agent(3)
        output.set_agent_state(3, AgentState.RUNNING)
        wait_until(
            lambda: (
                transport.snapshot_count() >= 2
                and transport.snapshots[-1].selected_slot == 3
                and transport.snapshots[-1].states[2] is AgentState.RUNNING
            )
        )
        output.close()

        self.assertEqual(transport.handshakes, 1)
        self.assertEqual(transport.snapshots[0].selected_slot, None)
        self.assertEqual(transport.snapshots[0].states, (AgentState.OFF,) * 5)
        self.assertEqual(transport.standby_count, 1)
        self.assertTrue(transport.closed)

    def test_sends_navigation_mode_with_the_latest_snapshot(self) -> None:
        transport = RecordingTransport()
        output = RawHidLedOutput(
            DeviceIdentity(0x8884, 0x0908),
            transport_factory=lambda: transport,
        )
        output.start()
        wait_until(lambda: transport.decision_modes == [False])

        output.set_navigation_mode(True)
        wait_until(lambda: transport.decision_modes[-1] is True)
        output.set_navigation_mode(False)
        wait_until(lambda: transport.decision_modes[-1] is False)
        output.close()

        self.assertEqual(transport.decision_modes, [False, True, False])

    def test_clears_selected_and_state_leds_before_shutdown(self) -> None:
        transport = RecordingTransport()
        output = RawHidLedOutput(
            DeviceIdentity(0x8884, 0x0908),
            transport_factory=lambda: transport,
        )
        output.set_selected_agent(2)
        output.set_agent_state(2, AgentState.NEEDS_APPROVAL)
        output.start()
        wait_until(
            lambda: (
                transport.snapshot_count() == 1
                and transport.snapshots[0].selected_slot == 2
            )
        )

        output.close()

        self.assertEqual(transport.snapshot_count(), 1)
        self.assertEqual(transport.standby_count, 1)
        self.assertTrue(transport.closed)

    def test_closes_transport_when_shutdown_clear_and_reporter_fail(self) -> None:
        class ShutdownFailureTransport(RecordingTransport):
            def set_standby_display(self):
                raise OSError("device removed during shutdown")

        def broken_reporter(message):
            if message.startswith("Raw HID shutdown clear failed"):
                raise OSError("output stream is closed")

        transport = ShutdownFailureTransport()
        output = RawHidLedOutput(
            DeviceIdentity(0x8884, 0x0908),
            transport_factory=lambda: transport,
            reporter=broken_reporter,
        )
        output.start()
        wait_until(lambda: transport.snapshot_count() == 1)

        output.close()

        self.assertTrue(transport.closed)

    def test_reconnects_and_sends_latest_snapshot_without_rejecting_update(
        self,
    ) -> None:
        disconnected = RecordingTransport(fail_snapshot=True)
        reconnected = RecordingTransport()
        transports = iter((disconnected, reconnected))
        messages = []
        output = RawHidLedOutput(
            DeviceIdentity(0x8884, 0x0908),
            transport_factory=lambda: next(transports),
            reporter=messages.append,
            backoff_seconds=(0.001,),
        )
        output.start()
        output.set_agent_state(5, AgentState.COMPLETED)
        wait_until(lambda: reconnected.snapshot_count() == 1)
        output.close()

        self.assertTrue(disconnected.closed)
        self.assertTrue(reconnected.closed)
        self.assertIs(reconnected.snapshots[0].states[4], AgentState.COMPLETED)
        self.assertIn("Raw HID connected.", messages)
        self.assertTrue(
            any(message.startswith("Raw HID disconnected:") for message in messages)
        )

    def test_retries_discovery_with_backoff(self) -> None:
        transport = RecordingTransport()
        attempts = 0
        messages = []

        def connect():
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise OSError("not found")
            return transport

        output = RawHidLedOutput(
            DeviceIdentity(0x8884, 0x0908),
            transport_factory=connect,
            reporter=messages.append,
            backoff_seconds=(0.001,),
        )
        output.start()
        wait_until(lambda: transport.snapshot_count() == 1)
        output.close()

        self.assertEqual(attempts, 2)
        self.assertTrue(messages[0].startswith("Raw HID unavailable: not found"))

    def test_state_updates_do_not_shorten_discovery_backoff(self) -> None:
        attempted = Event()
        attempts = 0

        def connect():
            nonlocal attempts
            attempts += 1
            attempted.set()
            raise OSError("not found")

        output = RawHidLedOutput(
            DeviceIdentity(0x8884, 0x0908),
            transport_factory=connect,
            backoff_seconds=(0.05,),
        )
        output.start()
        self.assertTrue(attempted.wait(timeout=1))
        for state in AgentState:
            output.set_agent_state(1, state)
        time.sleep(0.01)
        output.close()

        self.assertEqual(attempts, 1)

    def test_snapshot_failure_uses_backoff_before_reconnecting(self) -> None:
        failed = Event()
        disconnected = Event()
        attempts = 0

        class FailingTransport(RecordingTransport):
            def set_state_snapshot(self, snapshot):
                failed.set()
                raise OSError("rejected")

        reconnected = RecordingTransport()

        def connect():
            nonlocal attempts
            attempts += 1
            return FailingTransport() if attempts == 1 else reconnected

        output = RawHidLedOutput(
            DeviceIdentity(0x8884, 0x0908),
            transport_factory=connect,
            reporter=lambda message: (
                disconnected.set()
                if message.startswith("Raw HID disconnected:")
                else None
            ),
            backoff_seconds=(0.02,),
        )
        output.start()
        self.assertTrue(failed.wait(timeout=1))
        self.assertTrue(disconnected.wait(timeout=1))
        output.accepted(2)
        output.set_selected_agent(2)
        wait_until(lambda: reconnected.snapshot_count() == 1)
        output.close()

        self.assertEqual(attempts, 2)
        self.assertEqual(reconnected.feedback, [])

    def test_semantic_poll_failure_uses_reconnect_backoff(self) -> None:
        attempted = Event()
        attempts = 0

        class PollFailureTransport(RecordingTransport):
            def get_info(self):
                return DeviceInfo(
                    protocol_minor=2,
                    firmware_version=(0, 3, 0),
                    slot_count=5,
                    capabilities=(
                        Capability.STATE_SNAPSHOT | Capability.SEMANTIC_CONTROLS
                    ),
                )

            def poll_control_event(self, timeout_ms=50):
                attempted.set()
                raise OSError("malformed event")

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

        def connect():
            nonlocal attempts
            attempts += 1
            return PollFailureTransport()

        output = RawHidLedOutput(
            DeviceIdentity(0x8884, 0x0908),
            transport_factory=connect,
            control_profiles=(profile,),
            backoff_seconds=(0.05,),
        )
        output.start()
        self.assertTrue(attempted.wait(timeout=1))
        time.sleep(0.01)
        output.close()

        self.assertEqual(attempts, 1)

    def test_recaptures_latest_snapshot_after_handshake(self) -> None:
        handshake_started = Event()
        release_handshake = Event()

        class BlockingHandshakeTransport(RecordingTransport):
            def get_info(self):
                handshake_started.set()
                assert release_handshake.wait(timeout=1)
                return super().get_info()

        transport = BlockingHandshakeTransport()
        output = RawHidLedOutput(
            DeviceIdentity(0x8884, 0x0908),
            transport_factory=lambda: transport,
        )
        output.start()
        self.assertTrue(handshake_started.wait(timeout=1))
        output.set_selected_agent(4)
        output.set_agent_state(4, AgentState.NEEDS_APPROVAL)
        release_handshake.set()
        wait_until(lambda: transport.snapshot_count() == 1)
        output.close()

        self.assertEqual(transport.snapshots[0].selected_slot, 4)
        self.assertIs(
            transport.snapshots[0].states[3],
            AgentState.NEEDS_APPROVAL,
        )

    def test_validates_slots_and_lifecycle(self) -> None:
        transport = RecordingTransport()
        output = RawHidLedOutput(
            DeviceIdentity(0x8884, 0x0908),
            transport_factory=lambda: transport,
        )

        with self.assertRaisesRegex(ValueError, "between 1 and 5"):
            output.set_selected_agent(0)
        with self.assertRaisesRegex(ValueError, "between 1 and 5"):
            output.set_agent_state(6, AgentState.ERROR)
        output.start()
        with self.assertRaisesRegex(ValueError, "already started"):
            output.start()
        output.close()


if __name__ == "__main__":
    unittest.main()
