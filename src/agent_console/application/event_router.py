from dataclasses import dataclass

from agent_console.application.agent_manager import AgentManager


@dataclass(frozen=True, slots=True)
class AgentSelect:
    slot: int


@dataclass(frozen=True, slots=True)
class AgentFocus:
    pass


@dataclass(frozen=True, slots=True)
class AgentTerminal:
    pass


@dataclass(frozen=True, slots=True)
class AgentView:
    pass


@dataclass(frozen=True, slots=True)
class AgentDiff:
    pass


@dataclass(frozen=True, slots=True)
class ApprovalAllow:
    pass


@dataclass(frozen=True, slots=True)
class ApprovalDeny:
    pass


@dataclass(frozen=True, slots=True)
class DecisionModeToggle:
    pass


@dataclass(frozen=True, slots=True)
class ModelSelect:
    pass


@dataclass(frozen=True, slots=True)
class ReasoningSelect:
    pass


ConsoleEvent = (
    AgentSelect
    | AgentFocus
    | AgentTerminal
    | AgentView
    | AgentDiff
    | ApprovalAllow
    | ApprovalDeny
    | DecisionModeToggle
    | ModelSelect
    | ReasoningSelect
)


@dataclass(slots=True)
class EventRouter:
    agent_manager: AgentManager

    def route(self, event: ConsoleEvent) -> None:
        match event:
            case AgentSelect(slot=slot):
                self.agent_manager.select(slot)
            case AgentFocus():
                self.agent_manager.focus_selected()
            case AgentTerminal():
                self.agent_manager.open_selected_terminal()
            case AgentView():
                self.agent_manager.show_selected_agent()
            case AgentDiff():
                self.agent_manager.show_selected_diff()
            case ApprovalAllow():
                self.agent_manager.approve_selected()
            case ApprovalDeny():
                self.agent_manager.deny_selected()
            case DecisionModeToggle():
                self.agent_manager.toggle_navigation_mode()
            case ModelSelect():
                self.agent_manager.open_model_selector()
            case ReasoningSelect():
                self.agent_manager.open_reasoning_selector()
