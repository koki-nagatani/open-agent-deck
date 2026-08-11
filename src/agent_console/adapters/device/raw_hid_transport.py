from __future__ import annotations

from collections import deque
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from importlib import import_module
from math import ceil
from time import monotonic
from typing import Protocol, runtime_checkable

from agent_console.adapters.device.raw_hid_protocol import (
    REPORT_SIZE,
    AckStatus,
    ActionFeedback,
    Capability,
    ControlEvent,
    ControlProfile,
    DecisionMode,
    DeviceInfo,
    DisplayMode,
    MessageType,
    StateSnapshot,
    decode_ack,
    decode_control_event,
    decode_info,
    decode_report,
    encode_action_feedback,
    encode_activate_control_profile,
    encode_control_profile,
    encode_decision_mode,
    encode_display_mode,
    encode_get_info,
    encode_state_snapshot,
)
from agent_console.domain.agent import AgentState


class RawHidTransportError(RuntimeError):
    """Raised when device discovery or Raw HID I/O fails."""


@dataclass(frozen=True, slots=True)
class DeviceIdentity:
    vendor_id: int
    product_id: int
    usage_page: int = 0xFF60
    usage_id: int = 0x61
    serial_number: str | None = None

    def __post_init__(self) -> None:
        for name, value in (
            ("vendor_id", self.vendor_id),
            ("product_id", self.product_id),
            ("usage_page", self.usage_page),
            ("usage_id", self.usage_id),
        ):
            if not 0 <= value <= 0xFFFF:
                raise ValueError(f"{name} must fit in 16 bits")


@runtime_checkable
class HidHandle(Protocol):
    def write(self, data: bytes) -> int: ...

    def read(self, maximum_length: int, timeout_ms: int) -> Sequence[int]: ...

    def close(self) -> None: ...


class HidBackend(Protocol):
    def enumerate(
        self, vendor_id: int, product_id: int
    ) -> Sequence[Mapping[str, object]]: ...

    def open_path(self, path: object) -> HidHandle: ...


class HidApiBackend:
    def __init__(self) -> None:
        try:
            self._module = import_module("hid")
        except ModuleNotFoundError as error:
            raise RawHidTransportError(
                "Raw HID support requires the 'device' optional dependency"
            ) from error

    def enumerate(
        self, vendor_id: int, product_id: int
    ) -> Sequence[Mapping[str, object]]:
        return self._module.enumerate(vendor_id, product_id)

    def open_path(self, path: object) -> HidHandle:
        handle = self._module.device()
        try:
            handle.open_path(path)
        except Exception:
            handle.close()
            raise
        return handle


@dataclass(slots=True)
class RawHidTransport:
    handle: HidHandle
    timeout_ms: int = 500
    attempts: int = 3
    _next_sequence: int = 0
    _closed: bool = False
    _negotiated: bool = False
    _capabilities: Capability = Capability.NONE
    _clock: Callable[[], float] = monotonic
    _control_events: deque[ControlEvent] = field(default_factory=deque)

    def __post_init__(self) -> None:
        if self.timeout_ms <= 0:
            raise ValueError("timeout_ms must be positive")
        if self.attempts <= 0:
            raise ValueError("attempts must be positive")

    @classmethod
    def connect(
        cls,
        identity: DeviceIdentity,
        *,
        backend: HidBackend | None = None,
        timeout_ms: int = 500,
        attempts: int = 3,
    ) -> RawHidTransport:
        if timeout_ms <= 0:
            raise ValueError("timeout_ms must be positive")
        if attempts <= 0:
            raise ValueError("attempts must be positive")
        selected_backend = backend or HidApiBackend()
        try:
            descriptors = selected_backend.enumerate(
                identity.vendor_id, identity.product_id
            )
        except Exception as error:
            raise RawHidTransportError("failed to enumerate Raw HID devices") from error
        matches = [
            descriptor
            for descriptor in descriptors
            if descriptor.get("usage_page") == identity.usage_page
            and descriptor.get("usage") == identity.usage_id
            and (
                identity.serial_number is None
                or descriptor.get("serial_number") == identity.serial_number
            )
        ]
        if not matches:
            raise RawHidTransportError("configured Raw HID device was not found")
        if len(matches) > 1:
            raise RawHidTransportError(
                "multiple Raw HID devices match; configure a unique serial number"
            )
        path = matches[0].get("path")
        if not isinstance(path, (bytes, str)) or not path:
            raise RawHidTransportError("Raw HID device has no usable path")
        try:
            handle = selected_backend.open_path(path)
        except Exception as error:
            raise RawHidTransportError("failed to open the Raw HID device") from error
        return cls(handle=handle, timeout_ms=timeout_ms, attempts=attempts)

    def get_info(self) -> DeviceInfo:
        sequence = self._sequence()
        response = self._exchange(
            encode_get_info(sequence),
            expected_type=MessageType.INFO,
            sequence=sequence,
        )
        try:
            info = decode_info(response)
            if info.slot_count != 5:
                raise RawHidTransportError(
                    f"device reports unsupported Agent slot count: {info.slot_count}"
                )
            if not info.capabilities & Capability.STATE_SNAPSHOT:
                raise RawHidTransportError("device does not support state snapshots")
        except (RawHidTransportError, ValueError) as error:
            self.close()
            if isinstance(error, RawHidTransportError):
                raise
            raise RawHidTransportError("device returned invalid INFO") from error
        self._negotiated = True
        self._capabilities = info.capabilities
        return info

    def set_state_snapshot(self, snapshot: StateSnapshot) -> None:
        if not self._negotiated:
            raise RawHidTransportError("Raw HID handshake has not completed")
        sequence = self._sequence()
        request = encode_state_snapshot(
            sequence,
            snapshot.selected_slot,
            snapshot.states,
        )
        response = self._exchange(
            request,
            expected_type=MessageType.ACK,
            sequence=sequence,
        )
        self._require_successful_ack(
            response,
            MessageType.SET_STATE_SNAPSHOT,
            "state snapshot",
        )

    def set_action_feedback(self, feedback: ActionFeedback) -> None:
        if not self._negotiated:
            raise RawHidTransportError("Raw HID handshake has not completed")
        if not self._capabilities & Capability.ACTION_FEEDBACK:
            raise RawHidTransportError("device does not support action feedback")
        sequence = self._sequence()
        request = encode_action_feedback(sequence, feedback)
        response = self._exchange(
            request,
            expected_type=MessageType.ACK,
            sequence=sequence,
        )
        self._require_successful_ack(
            response,
            MessageType.SET_ACTION_FEEDBACK,
            "action feedback",
        )

    def set_standby_display(self) -> None:
        if not self._negotiated:
            raise RawHidTransportError("Raw HID handshake has not completed")
        if not self._capabilities & Capability.STANDBY_DISPLAY:
            self.set_state_snapshot(StateSnapshot(None, (AgentState.OFF,) * 5))
            return
        sequence = self._sequence()
        response = self._exchange(
            encode_display_mode(sequence, DisplayMode.STANDBY),
            expected_type=MessageType.ACK,
            sequence=sequence,
        )
        self._require_successful_ack(
            response,
            MessageType.SET_DISPLAY_MODE,
            "standby display",
        )

    def set_decision_mode(self, enabled: bool) -> None:
        if not self._negotiated:
            raise RawHidTransportError("Raw HID handshake has not completed")
        if not self._capabilities & Capability.DECISION_MODE_DISPLAY:
            return
        sequence = self._sequence()
        mode = DecisionMode.NAVIGATION if enabled else DecisionMode.INACTIVE
        response = self._exchange(
            encode_decision_mode(sequence, mode),
            expected_type=MessageType.ACK,
            sequence=sequence,
        )
        self._require_successful_ack(
            response,
            MessageType.SET_DECISION_MODE,
            "decision mode",
        )

    def set_control_profiles(
        self,
        generation: int,
        profiles: Sequence[ControlProfile],
        *,
        lease_ms: int,
    ) -> None:
        self._require_semantic_controls()
        for profile in profiles:
            sequence = self._sequence()
            response = self._exchange(
                encode_control_profile(sequence, generation, profile),
                expected_type=MessageType.ACK,
                sequence=sequence,
            )
            self._require_successful_ack(
                response,
                MessageType.SET_CONTROL_PROFILE,
                "control profile",
            )
        self.renew_control_lease(generation, len(profiles), lease_ms=lease_ms)

    def renew_control_lease(
        self, generation: int, profile_count: int, *, lease_ms: int
    ) -> None:
        self._require_semantic_controls()
        sequence = self._sequence()
        response = self._exchange(
            encode_activate_control_profile(
                sequence, generation, profile_count, lease_ms
            ),
            expected_type=MessageType.ACK,
            sequence=sequence,
        )
        self._require_successful_ack(
            response,
            MessageType.ACTIVATE_CONTROL_PROFILE,
            "control profile activation",
        )

    def poll_control_event(self, timeout_ms: int = 50) -> ControlEvent | None:
        self._require_semantic_controls()
        if self._control_events:
            return self._control_events.popleft()
        response = self._read_report(timeout_ms)
        if response is None or response.message_type != MessageType.CONTROL_EVENT:
            return None
        try:
            return decode_control_event(response)
        except ValueError as error:
            raise RawHidTransportError(
                "device returned invalid control event"
            ) from error

    def _require_semantic_controls(self) -> None:
        if not self._negotiated:
            raise RawHidTransportError("Raw HID handshake has not completed")
        if not self._capabilities & Capability.SEMANTIC_CONTROLS:
            raise RawHidTransportError("device does not support semantic controls")

    def _require_successful_ack(
        self,
        response,
        request_type: MessageType,
        display_name: str,
    ) -> None:
        try:
            acknowledgement = decode_ack(response)
            if acknowledgement.request_type != request_type:
                raise RawHidTransportError("device acknowledged the wrong request type")
            if acknowledgement.status is not AckStatus.SUCCESS:
                raise RawHidTransportError(
                    f"device rejected {display_name}: "
                    f"{acknowledgement.status.name.lower()}"
                )
        except (RawHidTransportError, ValueError) as error:
            self.close()
            if isinstance(error, RawHidTransportError):
                raise
            raise RawHidTransportError("device returned invalid ACK") from error

    def close(self) -> None:
        if not self._closed:
            self.handle.close()
            self._closed = True

    def __enter__(self) -> RawHidTransport:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _exchange(self, request: bytes, *, expected_type: int, sequence: int):
        if self._closed:
            raise RawHidTransportError("Raw HID device is closed")
        for _ in range(self.attempts):
            try:
                written = self.handle.write(b"\x00" + request)
                if written != REPORT_SIZE + 1:
                    raise RawHidTransportError(
                        f"incomplete Raw HID write: {written} bytes"
                    )
            except RawHidTransportError:
                self.close()
                raise
            except Exception as error:
                self.close()
                raise RawHidTransportError("Raw HID I/O failed") from error
            deadline = self._clock() + self.timeout_ms / 1000
            while (remaining := deadline - self._clock()) > 0:
                try:
                    response_data = self.handle.read(
                        REPORT_SIZE,
                        max(1, ceil(remaining * 1000)),
                    )
                except Exception as error:
                    self.close()
                    raise RawHidTransportError("Raw HID I/O failed") from error
                if not response_data:
                    break
                try:
                    response = decode_report(bytes(response_data))
                except ValueError:
                    continue
                if response.message_type == MessageType.CONTROL_EVENT:
                    with suppress(ValueError):
                        self._control_events.append(decode_control_event(response))
                    continue
                if (
                    response.sequence == sequence
                    and response.message_type == expected_type
                ):
                    return response
        self.close()
        raise RawHidTransportError(
            f"Raw HID response timed out after {self.attempts} attempts"
        )

    def _read_report(self, timeout_ms: int):
        if self._closed:
            raise RawHidTransportError("Raw HID device is closed")
        try:
            data = self.handle.read(REPORT_SIZE, timeout_ms)
        except Exception as error:
            self.close()
            raise RawHidTransportError("Raw HID I/O failed") from error
        if not data:
            return None
        try:
            return decode_report(bytes(data))
        except ValueError:
            return None

    def _sequence(self) -> int:
        sequence = self._next_sequence
        self._next_sequence = (sequence + 1) & 0xFF
        return sequence
