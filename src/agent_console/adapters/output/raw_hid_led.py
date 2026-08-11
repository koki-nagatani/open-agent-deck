from __future__ import annotations

from collections import deque
from collections.abc import Callable, Sequence
from contextlib import suppress
from queue import Empty, Queue
from threading import Condition, Thread
from time import monotonic
from typing import Protocol

from agent_console.adapters.device.raw_hid_protocol import (
    ActionFeedback,
    Capability,
    ControlProfile,
    DeviceInfo,
    StateSnapshot,
    action_name_for_semantic,
)
from agent_console.adapters.device.raw_hid_transport import (
    DeviceIdentity,
    HidApiBackend,
    RawHidTransport,
)
from agent_console.domain.agent import AgentState


class SnapshotTransport(Protocol):
    def get_info(self) -> DeviceInfo: ...

    def set_state_snapshot(self, snapshot: StateSnapshot) -> None: ...

    def set_standby_display(self) -> None: ...

    def set_decision_mode(self, enabled: bool) -> None: ...

    def set_action_feedback(self, feedback: ActionFeedback) -> None: ...

    def set_control_profiles(
        self,
        generation: int,
        profiles: Sequence[ControlProfile],
        *,
        lease_ms: int,
    ) -> None: ...

    def renew_control_lease(
        self, generation: int, profile_count: int, *, lease_ms: int
    ) -> None: ...

    def poll_control_event(self, timeout_ms: int = 50): ...

    def close(self) -> None: ...


class RawHidLedOutput:
    def __init__(
        self,
        identity: DeviceIdentity,
        *,
        transport_factory: Callable[[], SnapshotTransport] | None = None,
        reporter: Callable[[str], None] | None = None,
        backoff_seconds: Sequence[float] = (1, 2, 4, 8, 16, 30),
        control_profiles: Sequence[ControlProfile] = (),
        control_lease_ms: int = 3000,
    ) -> None:
        if not backoff_seconds or any(delay <= 0 for delay in backoff_seconds):
            raise ValueError("Raw HID reconnect backoff must contain positive delays")
        if transport_factory is None:
            # hidapi's macOS backend owns a CFRunLoop-bound HID manager. Import and
            # initialize it on the process main thread, then reuse it in the worker.
            backend = HidApiBackend()
            self._transport_factory = lambda: RawHidTransport.connect(
                identity,
                backend=backend,
            )
        else:
            self._transport_factory = transport_factory
        self._reporter = reporter or (lambda _message: None)
        self._backoff_seconds = tuple(backoff_seconds)
        self._control_profiles = tuple(control_profiles)
        self._control_lease_ms = control_lease_ms
        if not 500 <= control_lease_ms <= 10000:
            raise ValueError("Raw HID control lease must be from 500 through 10000 ms")
        self._condition = Condition()
        self._selected_slot: int | None = None
        self._states = [AgentState.OFF] * 5
        self._navigation_mode = False
        self._version = 0
        self._feedback: deque[ActionFeedback] = deque()
        self._feedback_supported = False
        self._stopped = False
        self._thread: Thread | None = None
        self._input: Queue[str | None] = Queue()

    def read_keys(self):
        while (action := self._input.get()) is not None:
            yield action

    def drain_actions(self):
        # Bound one Quartz cycle so an untrusted/noisy device cannot starve an
        # already pending keyboard action.
        for _ in range(min(self._input.qsize(), 32)):
            try:
                action = self._input.get_nowait()
            except Empty:
                return
            if action is None:
                return
            yield action

    def start(self) -> None:
        with self._condition:
            if self._thread is not None:
                raise ValueError("Raw HID LED output has already started")
            self._thread = Thread(
                target=self._run,
                name="open-agent-raw-hid-led",
                daemon=True,
            )
            self._thread.start()

    def set_selected_agent(self, slot: int | None) -> None:
        if slot is not None and not 1 <= slot <= 5:
            raise ValueError(f"Agent slot must be between 1 and 5: {slot}")
        with self._condition:
            self._selected_slot = slot
            self._version += 1
            self._condition.notify_all()

    def set_agent_state(self, slot: int, state: AgentState) -> None:
        if not 1 <= slot <= 5:
            raise ValueError(f"Agent slot must be between 1 and 5: {slot}")
        with self._condition:
            self._states[slot - 1] = state
            self._version += 1
            self._condition.notify_all()

    def set_navigation_mode(self, enabled: bool) -> None:
        with self._condition:
            self._navigation_mode = enabled
            self._version += 1
            self._condition.notify_all()

    def accepted(self, slot: int) -> None:
        self._queue_feedback(slot, ActionFeedback.ACCEPTED)

    def rejected(self, slot: int) -> None:
        self._queue_feedback(slot, ActionFeedback.REJECTED)

    def _queue_feedback(self, slot: int, feedback: ActionFeedback) -> None:
        if not 1 <= slot <= 5:
            raise ValueError(f"Agent slot must be between 1 and 5: {slot}")
        with self._condition:
            if self._feedback_supported and not self._stopped:
                self._feedback.append(feedback)
                self._condition.notify_all()

    def close(self) -> None:
        with self._condition:
            self._stopped = True
            self._condition.notify_all()
            thread = self._thread
        if thread is not None:
            thread.join()
        self._input.put(None)

    def _run(self) -> None:
        transport: SnapshotTransport | None = None
        sent_version = -1
        backoff_index = 0
        semantic_supported = False
        next_lease_renewal = 0.0
        try:
            while True:
                with self._condition:
                    if self._stopped:
                        return

                if transport is None:
                    try:
                        transport = self._transport_factory()
                        info = transport.get_info()
                        semantic_supported = bool(
                            self._control_profiles
                            and info.capabilities & Capability.SEMANTIC_CONTROLS
                        )
                        if semantic_supported:
                            transport.set_control_profiles(
                                1,
                                self._control_profiles,
                                lease_ms=self._control_lease_ms,
                            )
                            next_lease_renewal = (
                                monotonic() + self._control_lease_ms / 2000
                            )
                    except Exception as error:
                        if transport is not None:
                            transport.close()
                            transport = None
                        delay = self._backoff_seconds[
                            min(backoff_index, len(self._backoff_seconds) - 1)
                        ]
                        backoff_index += 1
                        self._reporter(
                            f"Raw HID unavailable: {error}; retrying in {delay:g}s."
                        )
                        with self._condition:
                            self._condition.wait_for(
                                lambda: self._stopped,
                                timeout=delay,
                            )
                        continue
                    sent_version = -1
                    with self._condition:
                        self._feedback_supported = bool(
                            info.capabilities & Capability.ACTION_FEEDBACK
                        )
                        self._feedback.clear()
                    self._reporter("Raw HID connected.")

                with self._condition:
                    if self._stopped:
                        return
                    snapshot = StateSnapshot(
                        self._selected_slot,
                        tuple(self._states),
                    )
                    version = self._version
                    navigation_mode = self._navigation_mode
                    feedback = self._feedback.popleft() if self._feedback else None

                if sent_version != version:
                    try:
                        transport.set_state_snapshot(snapshot)
                        transport.set_decision_mode(navigation_mode)
                    except Exception as error:
                        transport.close()
                        transport = None
                        semantic_supported = False
                        with self._condition:
                            self._feedback.clear()
                            self._feedback_supported = False
                        delay = self._backoff_seconds[
                            min(backoff_index, len(self._backoff_seconds) - 1)
                        ]
                        backoff_index += 1
                        self._reporter(
                            f"Raw HID disconnected: {error}; retrying in {delay:g}s."
                        )
                        with self._condition:
                            self._condition.wait_for(
                                lambda: self._stopped,
                                timeout=delay,
                            )
                        continue
                    sent_version = version
                    if not semantic_supported:
                        backoff_index = 0

                if feedback is not None:
                    try:
                        transport.set_action_feedback(feedback)
                    except Exception as error:
                        transport.close()
                        transport = None
                        semantic_supported = False
                        delay = self._backoff_seconds[
                            min(backoff_index, len(self._backoff_seconds) - 1)
                        ]
                        backoff_index += 1
                        with self._condition:
                            self._feedback.clear()
                            self._feedback_supported = False
                        self._reporter(
                            f"Raw HID disconnected: {error}; retrying in {delay:g}s."
                        )
                        with self._condition:
                            self._condition.wait_for(
                                lambda: self._stopped,
                                timeout=delay,
                            )
                        continue

                if semantic_supported:
                    try:
                        event = transport.poll_control_event(timeout_ms=50)
                        if event is not None and event.pressed:
                            self._input.put(action_name_for_semantic(event.action))
                        if monotonic() >= next_lease_renewal:
                            transport.renew_control_lease(
                                1,
                                len(self._control_profiles),
                                lease_ms=self._control_lease_ms,
                            )
                            next_lease_renewal = (
                                monotonic() + self._control_lease_ms / 2000
                            )
                        backoff_index = 0
                    except Exception as error:
                        transport.close()
                        transport = None
                        semantic_supported = False
                        with self._condition:
                            self._feedback.clear()
                            self._feedback_supported = False
                        delay = self._backoff_seconds[
                            min(backoff_index, len(self._backoff_seconds) - 1)
                        ]
                        backoff_index += 1
                        self._reporter(
                            f"Raw HID disconnected: {error}; retrying in {delay:g}s."
                        )
                        with self._condition:
                            self._condition.wait_for(
                                lambda: self._stopped,
                                timeout=delay,
                            )
                        continue

                with self._condition:
                    if (
                        not self._stopped
                        and self._version == sent_version
                        and not self._feedback
                    ):
                        self._condition.wait(timeout=0 if semantic_supported else None)
        finally:
            with self._condition:
                self._feedback_supported = False
                self._feedback.clear()
            if transport is not None:
                try:
                    transport.set_standby_display()
                except Exception as error:
                    with suppress(Exception):
                        self._reporter(f"Raw HID shutdown clear failed: {error}.")
                finally:
                    transport.close()
