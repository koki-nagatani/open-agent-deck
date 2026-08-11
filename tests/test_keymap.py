import unittest

from agent_console.adapters.input.keymap import Keymap, event_for_action
from agent_console.application.event_router import (
    AgentDiff,
    AgentFocus,
    AgentSelect,
    AgentTerminal,
    AgentView,
    ApprovalAllow,
    ApprovalDeny,
    DecisionModeToggle,
    ModelSelect,
    ReasoningSelect,
)


class KeymapTest(unittest.TestCase):
    def test_maps_f15_to_agent_three(self) -> None:
        keymap = Keymap({"F15": "agent.select.3"})

        self.assertEqual(keymap.event_for_key("F15"), AgentSelect(slot=3))

    def test_rejects_unknown_key(self) -> None:
        keymap = Keymap({"F15": "agent.select.3"})

        with self.assertRaisesRegex(ValueError, "unmapped key"):
            keymap.event_for_key("F12")

    def test_maps_f23_to_agent_focus(self) -> None:
        keymap = Keymap({"F23": "agent.focus"})

        self.assertEqual(keymap.event_for_key("F23"), AgentFocus())

    def test_maps_modified_key_to_agent_terminal(self) -> None:
        keymap = Keymap({"Shift+F16": "agent.terminal"})

        self.assertEqual(keymap.event_for_key("Shift+F16"), AgentTerminal())

    def test_maps_modified_key_to_agent_view(self) -> None:
        keymap = Keymap({"Shift+F15": "agent.view"})

        self.assertEqual(keymap.event_for_key("Shift+F15"), AgentView())

    def test_maps_modified_key_to_diff(self) -> None:
        keymap = Keymap({"Shift+F13": "view.diff"})

        self.assertEqual(keymap.event_for_key("Shift+F13"), AgentDiff())

    def test_maps_physical_approval_actions(self) -> None:
        keymap = Keymap(
            {
                "Shift+F16": "approval.accept",
                "Shift+F17": "approval.reject",
            }
        )

        self.assertEqual(keymap.event_for_key("Shift+F16"), ApprovalAllow())
        self.assertEqual(keymap.event_for_key("Shift+F17"), ApprovalDeny())

    def test_decodes_semantic_action_without_a_keyboard_key(self) -> None:
        self.assertEqual(event_for_action("agent.select.5"), AgentSelect(slot=5))
        self.assertEqual(event_for_action("approval.accept"), ApprovalAllow())
        self.assertEqual(event_for_action("decision.mode.toggle"), DecisionModeToggle())

    def test_maps_provider_selector_actions(self) -> None:
        keymap = Keymap(
            {
                "Ctrl+F17": "provider.model.select",
                "Ctrl+F18": "provider.reasoning.select",
            }
        )

        self.assertEqual(keymap.event_for_key("Ctrl+F17"), ModelSelect())
        self.assertEqual(keymap.event_for_key("Ctrl+F18"), ReasoningSelect())

    def test_rejects_selection_outside_the_five_slots(self) -> None:
        with self.assertRaisesRegex(ValueError, "invalid agent selection"):
            event_for_action("agent.select.6")


if __name__ == "__main__":
    unittest.main()
