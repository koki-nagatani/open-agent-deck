from collections import deque
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass
from importlib import import_module
from typing import Any

FUNCTION_KEY_NAMES = {
    0x40: "F17",
    0x4F: "F18",
    0x50: "F19",
    0x5A: "F20",
    0x69: "F13",
    0x6A: "F16",
    0x6B: "F14",
    0x71: "F15",
}

MODIFIER_FLAGS = (
    ("Ctrl", "kCGEventFlagMaskControl"),
    ("Shift", "kCGEventFlagMaskShift"),
    ("Option", "kCGEventFlagMaskAlternate"),
    ("Command", "kCGEventFlagMaskCommand"),
)


def key_name_for_code(
    keycode: int,
    custom_keycodes: Mapping[int, str] | None = None,
) -> str | None:
    return (custom_keycodes or {}).get(keycode, FUNCTION_KEY_NAMES.get(keycode))


def modified_key_name(quartz: Any, event: Any, key_name: str) -> str:
    flags = quartz.CGEventGetFlags(event)
    modifiers = [
        name for name, constant in MODIFIER_FLAGS if flags & getattr(quartz, constant)
    ]
    return "+".join((*modifiers, key_name))


def load_quartz() -> Any:
    try:
        return import_module("Quartz")
    except ImportError as error:
        raise ValueError(
            "macOS keyboard input requires the 'macos' extra; "
            "install with: uv tool install --force '.[macos]'"
        ) from error


@dataclass(slots=True)
class QuartzKeyboardInput:
    configured_keys: Collection[str] = ()
    custom_keycodes: Mapping[int, str] | None = None
    show_keycodes: bool = False
    backend: Any | None = None
    additional_events: Callable[[], Iterable[str]] | None = None

    def read_keys(self) -> Iterator[str]:
        quartz = self.backend or load_quartz()
        pending: deque[str] = deque()
        suppressed_keycodes: set[int] = set()
        event_tap: Any | None = None
        disabled_by_user = False

        def receive_event(
            proxy: Any,
            event_type: int,
            event: Any,
            reference: Any,
        ) -> Any:
            nonlocal disabled_by_user
            del proxy, reference
            if event_type == quartz.kCGEventTapDisabledByTimeout:
                suppressed_keycodes.clear()
                quartz.CGEventTapEnable(event_tap, True)
                return event
            if event_type == quartz.kCGEventTapDisabledByUserInput:
                suppressed_keycodes.clear()
                disabled_by_user = True
                return event
            keycode = quartz.CGEventGetIntegerValueField(
                event,
                quartz.kCGKeyboardEventKeycode,
            )
            if event_type == quartz.kCGEventKeyUp:
                if keycode in suppressed_keycodes:
                    suppressed_keycodes.remove(keycode)
                    return None
                return event
            autorepeat = quartz.CGEventGetIntegerValueField(
                event,
                quartz.kCGKeyboardEventAutorepeat,
            )
            if autorepeat:
                return None if keycode in suppressed_keycodes else event
            base_key_name = key_name_for_code(keycode, self.custom_keycodes)
            if self.show_keycodes:
                diagnostic_name = f"KEYCODE_{keycode}"
                pending.append(modified_key_name(quartz, event, diagnostic_name))
                return event
            key_name = (
                modified_key_name(quartz, event, base_key_name)
                if base_key_name is not None
                else None
            )
            if key_name in self.configured_keys:
                pending.append(key_name)
                suppressed_keycodes.add(keycode)
                return None
            return event

        event_tap = quartz.CGEventTapCreate(
            quartz.kCGSessionEventTap,
            quartz.kCGHeadInsertEventTap,
            quartz.kCGEventTapOptionDefault,
            (1 << quartz.kCGEventKeyDown) | (1 << quartz.kCGEventKeyUp),
            receive_event,
            None,
        )
        if event_tap is None:
            raise ValueError(
                "macOS keyboard control is unavailable; enable Accessibility "
                "permission for the application running this command"
            )

        run_loop = quartz.CFRunLoopGetCurrent()
        source = quartz.CFMachPortCreateRunLoopSource(None, event_tap, 0)
        quartz.CFRunLoopAddSource(
            run_loop,
            source,
            quartz.kCFRunLoopCommonModes,
        )
        quartz.CGEventTapEnable(event_tap, True)

        def keys() -> Iterator[str]:
            try:
                while True:
                    quartz.CFRunLoopRunInMode(
                        quartz.kCFRunLoopDefaultMode,
                        0.25,
                        True,
                    )
                    if disabled_by_user:
                        raise ValueError(
                            "macOS disabled keyboard control; restore Accessibility "
                            "permission, then restart the Open Agent Deck service"
                        )
                    # Agent selection arrives over Raw HID while actions such as
                    # Focus arrive through Quartz. Drain the earlier device event
                    # first so a rapid Select -> Focus sequence cannot target the
                    # previously selected Agent.
                    if self.additional_events is not None:
                        yield from self.additional_events()
                    while pending:
                        yield pending.popleft()
            finally:
                quartz.CGEventTapEnable(event_tap, False)
                quartz.CFRunLoopRemoveSource(
                    run_loop,
                    source,
                    quartz.kCFRunLoopCommonModes,
                )

        return keys()
