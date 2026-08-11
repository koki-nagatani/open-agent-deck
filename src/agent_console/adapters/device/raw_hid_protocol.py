from collections.abc import Iterable
from dataclasses import dataclass
from enum import IntEnum, IntFlag
from typing import Final

from agent_console.domain.agent import AgentState

REPORT_SIZE: Final = 32
PAYLOAD_SIZE: Final = 24
PROTOCOL_MAJOR: Final = 1
PROTOCOL_MINOR: Final = 5
SLOT_COUNT: Final = 5
MAGIC: Final = b"OA"


class MessageType(IntEnum):
    GET_INFO = 0x01
    SET_STATE_SNAPSHOT = 0x10
    SET_ACTION_FEEDBACK = 0x11
    SET_CONTROL_PROFILE = 0x12
    ACTIVATE_CONTROL_PROFILE = 0x13
    SET_DISPLAY_MODE = 0x14
    SET_DECISION_MODE = 0x15
    CONTROL_EVENT = 0x20
    ACK = 0x7F
    INFO = 0x81


class ReportFlag(IntFlag):
    NONE = 0
    ACK_REQUIRED = 1 << 0


class AckStatus(IntEnum):
    SUCCESS = 0x00
    UNSUPPORTED_MESSAGE_TYPE = 0x02
    INVALID_PAYLOAD_LENGTH = 0x03
    INVALID_PAYLOAD_VALUE = 0x04
    DEVICE_ERROR = 0x05


class Capability(IntFlag):
    NONE = 0
    STATE_SNAPSHOT = 1 << 0
    ACTION_FEEDBACK = 1 << 1
    SEMANTIC_CONTROLS = 1 << 2
    STANDBY_DISPLAY = 1 << 3
    DECISION_MODE_DISPLAY = 1 << 4


class ActionFeedback(IntEnum):
    ACCEPTED = 0x01
    REJECTED = 0x02


class DisplayMode(IntEnum):
    ACTIVE = 0x00
    STANDBY = 0x01


class DecisionMode(IntEnum):
    INACTIVE = 0x00
    NAVIGATION = 0x01


class SemanticAction(IntEnum):
    SELECT_AGENT_1 = 0x01
    SELECT_AGENT_2 = 0x02
    SELECT_AGENT_3 = 0x03
    SELECT_AGENT_4 = 0x04
    SELECT_AGENT_5 = 0x05
    DECISION_CONFIRM = 0x10
    DECISION_BACK = 0x11
    DECISION_MODE_TOGGLE = 0x12
    APPROVAL_ACCEPT = DECISION_CONFIRM
    APPROVAL_REJECT = DECISION_BACK


class DisconnectedBehavior(IntEnum):
    KEYBOARD = 0x00
    NO_OP = 0x01


class RawHidProtocolError(ValueError):
    """Raised when a report violates the Raw HID protocol contract."""


@dataclass(frozen=True, slots=True)
class Report:
    message_type: int
    sequence: int
    flags: int
    payload: bytes


@dataclass(frozen=True, slots=True)
class DeviceInfo:
    protocol_minor: int
    firmware_version: tuple[int, int, int]
    slot_count: int
    capabilities: Capability


@dataclass(frozen=True, slots=True)
class StateSnapshot:
    selected_slot: int | None
    states: tuple[AgentState, AgentState, AgentState, AgentState, AgentState]


@dataclass(frozen=True, slots=True)
class Acknowledgement:
    request_type: int
    status: AckStatus


@dataclass(frozen=True, slots=True)
class ControlProfile:
    profile_id: int
    qmk_keycode: int
    action: SemanticAction
    disconnected_behavior: DisconnectedBehavior
    led_index: int
    available_color: tuple[int, int, int]
    feedback_color: tuple[int, int, int]
    feedback_duration_ms: int


@dataclass(frozen=True, slots=True)
class ControlEvent:
    action: SemanticAction
    pressed: bool
    event_sequence: int


_ACTION_NAMES: Final = {
    "agent.select.1": SemanticAction.SELECT_AGENT_1,
    "agent.select.2": SemanticAction.SELECT_AGENT_2,
    "agent.select.3": SemanticAction.SELECT_AGENT_3,
    "agent.select.4": SemanticAction.SELECT_AGENT_4,
    "agent.select.5": SemanticAction.SELECT_AGENT_5,
    "approval.accept": SemanticAction.DECISION_CONFIRM,
    "approval.reject": SemanticAction.DECISION_BACK,
    "decision.confirm": SemanticAction.DECISION_CONFIRM,
    "decision.back": SemanticAction.DECISION_BACK,
    "decision.mode.toggle": SemanticAction.DECISION_MODE_TOGGLE,
}
_ACTION_VALUES: Final = {value: key for key, value in _ACTION_NAMES.items()}
_QMK_FKEYS: Final = {f"F{number}": 0x68 + number - 13 for number in range(13, 21)}


def semantic_action_for_name(action: str) -> SemanticAction:
    try:
        return _ACTION_NAMES[action]
    except KeyError as error:
        raise RawHidProtocolError(f"unsupported semantic action: {action}") from error


def action_name_for_semantic(action: SemanticAction) -> str:
    try:
        return _ACTION_VALUES[action]
    except KeyError as error:
        raise RawHidProtocolError(f"unsupported semantic action: {action}") from error


def qmk_keycode_for_name(key: str) -> int:
    try:
        return _QMK_FKEYS[key.upper()]
    except KeyError as error:
        raise RawHidProtocolError(f"unsupported control key: {key}") from error


_STATE_TO_WIRE: Final = {
    AgentState.OFF: 0x00,
    AgentState.IDLE: 0x01,
    AgentState.RUNNING: 0x02,
    AgentState.NEEDS_INPUT: 0x03,
    AgentState.NEEDS_APPROVAL: 0x04,
    AgentState.COMPLETED: 0x05,
    AgentState.ERROR: 0x06,
    AgentState.INTERRUPTED: 0x07,
}
_WIRE_TO_STATE: Final = {value: key for key, value in _STATE_TO_WIRE.items()}


def encode_get_info(sequence: int) -> bytes:
    return encode_report(MessageType.GET_INFO, sequence)


def encode_state_snapshot(
    sequence: int,
    selected_slot: int | None,
    states: Iterable[AgentState],
) -> bytes:
    state_tuple = tuple(states)
    if len(state_tuple) != SLOT_COUNT:
        raise RawHidProtocolError("state snapshot must contain exactly five slots")
    if selected_slot is not None and not 1 <= selected_slot <= SLOT_COUNT:
        raise RawHidProtocolError("selected slot must be between 1 and 5")
    try:
        encoded_states = bytes(_STATE_TO_WIRE[state] for state in state_tuple)
    except KeyError as error:
        raise RawHidProtocolError(
            f"unsupported Agent state: {error.args[0]!r}"
        ) from error
    payload = bytes((selected_slot or 0,)) + encoded_states
    return encode_report(
        MessageType.SET_STATE_SNAPSHOT,
        sequence,
        payload,
        flags=ReportFlag.ACK_REQUIRED,
    )


def encode_action_feedback(sequence: int, feedback: ActionFeedback) -> bytes:
    try:
        encoded = ActionFeedback(feedback)
    except ValueError as error:
        raise RawHidProtocolError(
            f"unsupported action feedback: {feedback!r}"
        ) from error
    return encode_report(
        MessageType.SET_ACTION_FEEDBACK,
        sequence,
        bytes((encoded,)),
        flags=ReportFlag.ACK_REQUIRED,
    )


def encode_display_mode(sequence: int, mode: DisplayMode) -> bytes:
    try:
        encoded = DisplayMode(mode)
    except ValueError as error:
        raise RawHidProtocolError(f"unsupported display mode: {mode!r}") from error
    return encode_report(
        MessageType.SET_DISPLAY_MODE,
        sequence,
        bytes((encoded,)),
        flags=ReportFlag.ACK_REQUIRED,
    )


def encode_decision_mode(sequence: int, mode: DecisionMode) -> bytes:
    try:
        encoded = DecisionMode(mode)
    except ValueError as error:
        raise RawHidProtocolError(f"unsupported decision mode: {mode!r}") from error
    return encode_report(
        MessageType.SET_DECISION_MODE,
        sequence,
        bytes((encoded,)),
        flags=ReportFlag.ACK_REQUIRED,
    )


def encode_control_profile(
    sequence: int, generation: int, profile: ControlProfile
) -> bytes:
    _require_byte("generation", generation)
    _require_byte("profile id", profile.profile_id)
    if not 0 <= profile.qmk_keycode <= 0xFFFF:
        raise RawHidProtocolError("QMK keycode must fit in two bytes")
    if not 0 <= profile.led_index < 22:
        raise RawHidProtocolError("LED index must be from 0 through 21")
    if not 50 <= profile.feedback_duration_ms <= 5000:
        raise RawHidProtocolError("feedback duration must be from 50 through 5000 ms")
    colors = bytes((*profile.available_color, *profile.feedback_color))
    payload = bytes((generation, profile.profile_id))
    payload += profile.qmk_keycode.to_bytes(2, "little")
    payload += bytes(
        (
            profile.action,
            profile.disconnected_behavior,
            profile.led_index,
        )
    )
    payload += colors + profile.feedback_duration_ms.to_bytes(2, "little")
    return encode_report(
        MessageType.SET_CONTROL_PROFILE,
        sequence,
        payload,
        flags=ReportFlag.ACK_REQUIRED,
    )


def encode_activate_control_profile(
    sequence: int, generation: int, profile_count: int, lease_ms: int
) -> bytes:
    _require_byte("generation", generation)
    _require_byte("profile count", profile_count)
    if not 500 <= lease_ms <= 10000:
        raise RawHidProtocolError("control lease must be from 500 through 10000 ms")
    payload = bytes((generation, profile_count)) + lease_ms.to_bytes(2, "little")
    return encode_report(
        MessageType.ACTIVATE_CONTROL_PROFILE,
        sequence,
        payload,
        flags=ReportFlag.ACK_REQUIRED,
    )


def decode_control_event(report: Report) -> ControlEvent:
    _require_message(report, MessageType.CONTROL_EVENT, payload_length=3)
    try:
        action = SemanticAction(report.payload[0])
    except ValueError as error:
        raise RawHidProtocolError(
            f"invalid semantic action: {report.payload[0]}"
        ) from error
    if report.payload[1] not in (0, 1):
        raise RawHidProtocolError("control event pressed value must be 0 or 1")
    return ControlEvent(action, bool(report.payload[1]), report.payload[2])


def encode_report(
    message_type: int,
    sequence: int,
    payload: bytes = b"",
    *,
    flags: int = ReportFlag.NONE,
) -> bytes:
    for name, value in (
        ("message type", message_type),
        ("sequence", sequence),
        ("flags", flags),
    ):
        if not 0 <= value <= 0xFF:
            raise RawHidProtocolError(f"{name} must fit in one byte")
    if len(payload) > PAYLOAD_SIZE:
        raise RawHidProtocolError("payload cannot exceed 24 bytes")
    header = MAGIC + bytes(
        (PROTOCOL_MAJOR, message_type, sequence, len(payload), flags, 0)
    )
    return header + payload.ljust(PAYLOAD_SIZE, b"\x00")


def decode_report(data: bytes) -> Report:
    if len(data) != REPORT_SIZE:
        raise RawHidProtocolError("Raw HID report must be exactly 32 bytes")
    if data[:2] != MAGIC:
        raise RawHidProtocolError("Raw HID report has invalid magic")
    if data[2] != PROTOCOL_MAJOR:
        raise RawHidProtocolError(f"unsupported protocol major: {data[2]}")
    payload_length = data[5]
    if payload_length > PAYLOAD_SIZE:
        raise RawHidProtocolError("Raw HID payload length exceeds 24 bytes")
    return Report(
        message_type=data[3],
        sequence=data[4],
        flags=data[6],
        payload=data[8 : 8 + payload_length],
    )


def decode_info(report: Report) -> DeviceInfo:
    _require_message(report, MessageType.INFO, payload_length=8)
    capabilities = Capability(int.from_bytes(report.payload[6:8], "little"))
    return DeviceInfo(
        protocol_minor=report.payload[0],
        firmware_version=tuple(report.payload[1:4]),
        slot_count=report.payload[4],
        capabilities=capabilities,
    )


def decode_state_snapshot(report: Report) -> StateSnapshot:
    _require_message(report, MessageType.SET_STATE_SNAPSHOT, payload_length=6)
    if not report.flags & ReportFlag.ACK_REQUIRED:
        raise RawHidProtocolError("state snapshot must require an ACK")
    selected = report.payload[0]
    if selected > SLOT_COUNT:
        raise RawHidProtocolError(f"invalid selected slot: {selected}")
    try:
        decoded_states = tuple(_WIRE_TO_STATE[value] for value in report.payload[1:])
    except KeyError as error:
        raise RawHidProtocolError(
            f"invalid Agent state value: {error.args[0]}"
        ) from error
    return StateSnapshot(
        selected_slot=selected or None,
        states=(
            decoded_states[0],
            decoded_states[1],
            decoded_states[2],
            decoded_states[3],
            decoded_states[4],
        ),
    )


def decode_ack(report: Report) -> Acknowledgement:
    _require_message(report, MessageType.ACK, payload_length=2)
    try:
        status = AckStatus(report.payload[1])
    except ValueError as error:
        raise RawHidProtocolError(f"invalid ACK status: {report.payload[1]}") from error
    return Acknowledgement(request_type=report.payload[0], status=status)


def _require_message(
    report: Report,
    message_type: MessageType,
    *,
    payload_length: int,
) -> None:
    if report.message_type != message_type:
        raise RawHidProtocolError(
            f"expected {message_type.name}, got message type 0x{report.message_type:02x}"
        )
    if len(report.payload) != payload_length:
        raise RawHidProtocolError(
            f"{message_type.name} payload must be {payload_length} bytes"
        )


def _require_byte(name: str, value: int) -> None:
    if not 0 <= value <= 0xFF:
        raise RawHidProtocolError(f"{name} must fit in one byte")
