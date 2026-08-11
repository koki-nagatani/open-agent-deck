from agent_console.adapters.input.keymap import Keymap, event_for_action
from agent_console.application.event_router import ConsoleEvent


class SemanticActionDecoder:
    def event_for_key(self, action: str) -> ConsoleEvent:
        return event_for_action(action)


class KeyboardAndSemanticActionDecoder:
    def __init__(self, keymap: Keymap) -> None:
        self._keymap = keymap

    def event_for_key(self, value: str) -> ConsoleEvent:
        if "." in value:
            return event_for_action(value)
        return self._keymap.event_for_key(value)
