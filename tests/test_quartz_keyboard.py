import unittest

from agent_console.adapters.input.quartz_keyboard import (
    QuartzKeyboardInput,
    key_name_for_code,
    modified_key_name,
)


class FakeQuartz:
    kCGEventTapDisabledByTimeout = -2
    kCGEventTapDisabledByUserInput = -1
    kCGSessionEventTap = 1
    kCGHeadInsertEventTap = 2
    kCGEventTapOptionDefault = 0
    kCGEventKeyDown = 10
    kCGEventKeyUp = 11
    kCGKeyboardEventKeycode = 9
    kCGKeyboardEventAutorepeat = 8
    kCGEventFlagMaskControl = 1 << 18
    kCGEventFlagMaskShift = 1 << 17
    kCGEventFlagMaskAlternate = 1 << 19
    kCGEventFlagMaskCommand = 1 << 20
    kCFRunLoopCommonModes = "common"
    kCFRunLoopDefaultMode = "default"

    def __init__(self, keycode: int, *, allow_tap: bool = True) -> None:
        self.keycode = keycode
        self.allow_tap = allow_tap
        self.callback = None
        self.enabled: list[bool] = []
        self.removed = False
        self.autorepeat = False
        self.flags = 0

    def CGEventTapCreate(self, *arguments):
        self.callback = arguments[-2]
        return "tap" if self.allow_tap else None

    def CGEventGetIntegerValueField(self, event, field):
        del event
        if field == self.kCGKeyboardEventAutorepeat:
            return int(self.autorepeat)
        return self.keycode

    def CGEventGetFlags(self, event):
        del event
        return self.flags

    def CFRunLoopGetCurrent(self):
        return "loop"

    def CFMachPortCreateRunLoopSource(self, allocator, tap, order):
        del allocator, tap, order
        return "source"

    def CFRunLoopAddSource(self, loop, source, mode):
        del loop, source, mode

    def CGEventTapEnable(self, tap, enabled):
        del tap
        self.enabled.append(enabled)

    def CFRunLoopRunInMode(self, mode, seconds, return_after_source):
        del mode, seconds, return_after_source
        self.callback(None, self.kCGEventKeyDown, object(), None)

    def CFRunLoopRemoveSource(self, loop, source, mode):
        del loop, source, mode
        self.removed = True


class QuartzKeyboardInputTest(unittest.TestCase):
    def test_maps_standard_function_key_codes(self) -> None:
        self.assertEqual(key_name_for_code(0x71), "F15")
        self.assertEqual(key_name_for_code(0x40), "F17")
        self.assertIsNone(key_name_for_code(1234))

    def test_normalizes_modifier_order(self) -> None:
        backend = FakeQuartz(0x69)
        backend.flags = backend.kCGEventFlagMaskShift | backend.kCGEventFlagMaskControl

        self.assertEqual(
            modified_key_name(backend, object(), "F13"),
            "Ctrl+Shift+F13",
        )

    def test_yields_configured_modified_key(self) -> None:
        backend = FakeQuartz(0x69)
        backend.flags = backend.kCGEventFlagMaskShift
        keys = QuartzKeyboardInput(
            configured_keys={"F13", "Shift+F13"},
            backend=backend,
        ).read_keys()

        self.assertEqual(next(keys), "Shift+F13")
        keys.close()

    def test_yields_known_key_and_cleans_up(self) -> None:
        backend = FakeQuartz(0x71)
        keys = QuartzKeyboardInput(configured_keys={"F15"}, backend=backend).read_keys()

        self.assertEqual(next(keys), "F15")
        keys.close()

        self.assertEqual(backend.enabled, [True, False])
        self.assertTrue(backend.removed)

    def test_user_disabled_tap_exits_without_reenabling_it(self) -> None:
        backend = FakeQuartz(0x71)
        keys = QuartzKeyboardInput(configured_keys={"F15"}, backend=backend).read_keys()
        self.assertEqual(next(keys), "F15")

        event = object()
        self.assertIs(
            backend.callback(
                None,
                backend.kCGEventTapDisabledByUserInput,
                event,
                None,
            ),
            event,
        )
        with self.assertRaisesRegex(ValueError, "disabled keyboard control"):
            next(keys)

        self.assertEqual(backend.enabled, [True, False])
        self.assertTrue(backend.removed)

    def test_timed_out_tap_is_reenabled(self) -> None:
        backend = FakeQuartz(0x71)
        keys = QuartzKeyboardInput(configured_keys={"F15"}, backend=backend).read_keys()
        self.assertEqual(next(keys), "F15")

        event = object()
        self.assertIs(
            backend.callback(
                None,
                backend.kCGEventTapDisabledByTimeout,
                event,
                None,
            ),
            event,
        )

        self.assertEqual(backend.enabled, [True, True])
        keys.close()

    def test_yields_additional_semantic_device_event(self) -> None:
        backend = FakeQuartz(117)
        pending = ["agent.select.3"]
        keys = QuartzKeyboardInput(
            configured_keys={"Shift+F13"},
            backend=backend,
            additional_events=lambda: tuple(pending),
        ).read_keys()
        pending.clear()

        # Refill after generator construction; the callback is polled each run-loop turn.
        pending.append("agent.select.3")
        self.assertEqual(next(keys), "agent.select.3")
        keys.close()

    def test_device_selection_precedes_keyboard_action_in_same_cycle(self) -> None:
        backend = FakeQuartz(0x6B)
        backend.flags = backend.kCGEventFlagMaskShift
        additional = ["agent.select.1"]

        def drain_additional():
            while additional:
                yield additional.pop(0)

        keys = QuartzKeyboardInput(
            configured_keys={"Shift+F14"},
            backend=backend,
            additional_events=drain_additional,
        ).read_keys()

        self.assertEqual(next(keys), "agent.select.1")
        self.assertEqual(next(keys), "Shift+F14")
        keys.close()

    def test_yields_every_keycode_in_diagnostic_mode(self) -> None:
        backend = FakeQuartz(0x71)
        backend.flags = backend.kCGEventFlagMaskShift
        keys = QuartzKeyboardInput(show_keycodes=True, backend=backend).read_keys()

        self.assertEqual(next(keys), "Shift+KEYCODE_113")
        keys.close()

    def test_ignores_autorepeated_key_down(self) -> None:
        backend = FakeQuartz(0x71)
        keys = QuartzKeyboardInput(configured_keys={"F15"}, backend=backend).read_keys()
        backend.autorepeat = True

        event = object()
        self.assertIs(
            backend.callback(None, backend.kCGEventKeyDown, event, None),
            event,
        )
        backend.autorepeat = False
        self.assertEqual(next(keys), "F15")
        keys.close()

    def test_consumes_autorepeat_after_configured_key_down(self) -> None:
        backend = FakeQuartz(0x71)
        keys = QuartzKeyboardInput(configured_keys={"F15"}, backend=backend).read_keys()
        event = object()

        self.assertIsNone(backend.callback(None, backend.kCGEventKeyDown, event, None))
        backend.autorepeat = True
        self.assertIsNone(backend.callback(None, backend.kCGEventKeyDown, event, None))
        backend.autorepeat = False
        self.assertIsNone(backend.callback(None, backend.kCGEventKeyUp, event, None))
        keys.close()

    def test_consumes_known_key_but_passes_unknown_key(self) -> None:
        backend = FakeQuartz(0x71)
        keys = QuartzKeyboardInput(configured_keys={"F15"}, backend=backend).read_keys()
        event = object()

        self.assertIsNone(backend.callback(None, backend.kCGEventKeyDown, event, None))
        backend.keycode = 117
        self.assertIs(
            backend.callback(None, backend.kCGEventKeyDown, event, None),
            event,
        )
        keys.close()

    def test_consumes_key_up_only_after_configured_key_down(self) -> None:
        backend = FakeQuartz(0x71)
        keys = QuartzKeyboardInput(configured_keys={"F15"}, backend=backend).read_keys()
        event = object()

        self.assertIsNone(backend.callback(None, backend.kCGEventKeyDown, event, None))
        self.assertIsNone(backend.callback(None, backend.kCGEventKeyUp, event, None))
        self.assertIs(
            backend.callback(None, backend.kCGEventKeyUp, event, None),
            event,
        )
        keys.close()

    def test_passes_unconfigured_key_up(self) -> None:
        backend = FakeQuartz(0x4F)
        keys = QuartzKeyboardInput(configured_keys={"F15"}, backend=backend).read_keys()
        event = object()

        self.assertIs(
            backend.callback(None, backend.kCGEventKeyUp, event, None),
            event,
        )
        keys.close()

    def test_custom_keycode_maps_to_configured_key(self) -> None:
        backend = FakeQuartz(126)
        keys = QuartzKeyboardInput(
            configured_keys={"F23"},
            custom_keycodes={126: "F23"},
            backend=backend,
        ).read_keys()

        self.assertEqual(next(keys), "F23")
        keys.close()

    def test_passes_known_but_unconfigured_key(self) -> None:
        backend = FakeQuartz(0x4F)
        keys = QuartzKeyboardInput(configured_keys={"F15"}, backend=backend).read_keys()
        event = object()

        self.assertIs(
            backend.callback(None, backend.kCGEventKeyDown, event, None),
            event,
        )
        keys.close()

    def test_reports_missing_permission(self) -> None:
        with self.assertRaisesRegex(ValueError, "Accessibility"):
            QuartzKeyboardInput(backend=FakeQuartz(0, allow_tap=False)).read_keys()

    def test_reenables_a_disabled_event_tap(self) -> None:
        backend = FakeQuartz(0x71)
        keys = QuartzKeyboardInput(configured_keys={"F15"}, backend=backend).read_keys()
        self.assertEqual(next(keys), "F15")

        backend.callback(
            None,
            backend.kCGEventTapDisabledByTimeout,
            object(),
            None,
        )
        event = object()
        self.assertIs(
            backend.callback(None, backend.kCGEventKeyUp, event, None),
            event,
        )
        keys.close()

        self.assertEqual(backend.enabled, [True, True, False])


if __name__ == "__main__":
    unittest.main()
