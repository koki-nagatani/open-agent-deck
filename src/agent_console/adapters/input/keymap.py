from agent_console.application.event_router import (
    AgentDiff,
    AgentFocus,
    AgentSelect,
    AgentTerminal,
    AgentView,
    ApprovalAllow,
    ApprovalDeny,
    ConsoleEvent,
    DecisionModeToggle,
    ModelSelect,
    ReasoningSelect,
)


class Keymap:
    def __init__(self, mappings: dict[str, str]) -> None:
        self._mappings = {key.upper(): action for key, action in mappings.items()}

    def event_for_key(self, key: str) -> ConsoleEvent:
        try:
            action = self._mappings[key.upper()]
        except KeyError as error:
            raise ValueError(f"unmapped key: {key}") from error

        return event_for_action(action)


def event_for_action(action: str) -> ConsoleEvent:
    if action == "agent.focus":
        return AgentFocus()
    if action == "agent.terminal":
        return AgentTerminal()
    if action == "agent.view":
        return AgentView()
    if action == "view.diff":
        return AgentDiff()
    if action in ("approval.accept", "decision.confirm"):
        return ApprovalAllow()
    if action in ("approval.reject", "decision.back"):
        return ApprovalDeny()
    if action == "decision.mode.toggle":
        return DecisionModeToggle()
    if action == "provider.model.select":
        return ModelSelect()
    if action == "provider.reasoning.select":
        return ReasoningSelect()

    prefix = "agent.select."
    if not action.startswith(prefix):
        raise ValueError(f"unsupported action: {action}")

    try:
        event = AgentSelect(slot=int(action.removeprefix(prefix)))
    except ValueError as error:
        raise ValueError(f"invalid agent selection action: {action}") from error
    if not 1 <= event.slot <= 5:
        raise ValueError(f"invalid agent selection action: {action}")
    return event
