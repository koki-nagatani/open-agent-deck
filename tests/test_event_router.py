import unittest

from agent_console.application.event_router import (
    AgentDiff,
    AgentFocus,
    AgentSelect,
    AgentTerminal,
    AgentView,
    ApprovalAllow,
    ApprovalDeny,
    DecisionModeToggle,
    EventRouter,
    ModelSelect,
    ReasoningSelect,
)


class RecordingAgentManager:
    def __init__(self) -> None:
        self.actions: list[tuple[str, int | None]] = []

    def select(self, slot: int) -> None:
        self.actions.append(("select", slot))

    def focus_selected(self) -> None:
        self.actions.append(("focus", None))

    def open_selected_terminal(self) -> None:
        self.actions.append(("terminal", None))

    def show_selected_diff(self) -> None:
        self.actions.append(("diff", None))

    def show_selected_agent(self) -> None:
        self.actions.append(("agent", None))

    def approve_selected(self) -> None:
        self.actions.append(("approve", None))

    def deny_selected(self) -> None:
        self.actions.append(("deny", None))

    def toggle_navigation_mode(self) -> None:
        self.actions.append(("navigation", None))

    def open_model_selector(self) -> None:
        self.actions.append(("model", None))

    def open_reasoning_selector(self) -> None:
        self.actions.append(("reasoning", None))


class EventRouterTest(unittest.TestCase):
    def test_routes_each_agent_action_independently(self) -> None:
        manager = RecordingAgentManager()
        router = EventRouter(manager)  # type: ignore[arg-type]

        router.route(AgentSelect(3))
        router.route(AgentFocus())
        router.route(AgentTerminal())
        router.route(AgentView())
        router.route(AgentDiff())
        router.route(ApprovalAllow())
        router.route(ApprovalDeny())
        router.route(DecisionModeToggle())
        router.route(ModelSelect())
        router.route(ReasoningSelect())

        self.assertEqual(
            manager.actions,
            [
                ("select", 3),
                ("focus", None),
                ("terminal", None),
                ("agent", None),
                ("diff", None),
                ("approve", None),
                ("deny", None),
                ("navigation", None),
                ("model", None),
                ("reasoning", None),
            ],
        )


if __name__ == "__main__":
    unittest.main()
