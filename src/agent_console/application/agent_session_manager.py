from dataclasses import dataclass
from pathlib import Path

from agent_console.application.ports.agent_configuration_store import (
    AgentConfigurationStore,
)
from agent_console.application.ports.agent_session_lifecycle import (
    AgentSessionLifecycle,
)
from agent_console.application.ports.configuration import ConfigurationLoader
from agent_console.domain.agent import AgentSlot


@dataclass(frozen=True, slots=True)
class AgentSessionStatus:
    agent: AgentSlot
    running: bool


@dataclass(slots=True)
class AgentSessionManager:
    configuration_loader: ConfigurationLoader
    configuration_store: AgentConfigurationStore
    sessions: AgentSessionLifecycle
    allow_auto_start: bool = True

    def list(self) -> tuple[AgentSessionStatus, ...]:
        return tuple(
            AgentSessionStatus(agent, self._is_running(agent))
            for agent in self.configuration_loader.load().agents
        )

    def start(self, slot: int) -> AgentSlot:
        with self.configuration_store.locked():
            agent = self._configured_agent(slot)
            return self._start_locked(agent, reject_running=True)

    def focus(self, slot: int) -> AgentSlot:
        if not self.allow_auto_start:
            agent = self._configured_agent(slot)
            session = self._session_name(agent)
            if not self.sessions.exists(session):
                raise ValueError(
                    "automatic Agent start requires initialized user configuration"
                )
            self.sessions.focus(session)
            return agent
        with self.configuration_store.locked():
            agent = self._configured_agent(slot)
            session = self._session_name(agent)
            if not self.sessions.exists(session):
                self._start_locked(agent, reject_running=False)
            self.sessions.focus(session)
            return agent

    def show(self, slot: int) -> AgentSlot:
        agent = self._configured_agent(slot)
        self.sessions.show_agent(self._session_name(agent))
        return agent

    def stop(self, slot: int) -> AgentSlot:
        with self.configuration_store.locked():
            agent = self._configured_agent(slot)
            session = self._session_name(agent)
            if not self.sessions.exists(session):
                raise ValueError(f"agent slot {slot} is not running")
            self.sessions.stop(session)
            return agent

    def remove(self, slot: int) -> AgentSlot:
        with self.configuration_store.locked():
            agent = self._configured_agent(slot)
            session = self._session_name(agent)
            if self.sessions.exists(session):
                raise ValueError(
                    f"agent slot {slot} is running; stop it before removing it"
                )
            self.configuration_store.clear_slot(slot)
            return agent

    def _configured_agent(self, slot: int) -> AgentSlot:
        if not 1 <= slot <= 5:
            raise ValueError("agent slot must be between 1 and 5")
        agent = self.configuration_loader.load().agents[slot - 1]
        if agent.provider is None:
            raise ValueError(f"agent slot {slot} is empty")
        return agent

    def _is_running(self, agent: AgentSlot) -> bool:
        return bool(
            agent.provider
            and agent.tmux_session
            and self.sessions.exists(agent.tmux_session)
        )

    def _start_locked(self, agent: AgentSlot, *, reject_running: bool) -> AgentSlot:
        session = self._session_name(agent)
        if self.sessions.exists(session):
            if reject_running:
                raise ValueError(f"agent slot {agent.number} is already running")
            return agent
        directory = self._launch_directory(agent)
        if not directory.is_dir():
            raise ValueError(f"agent launch directory does not exist: {directory}")
        self.sessions.create(session, directory, agent.provider, agent.number)
        return agent

    @staticmethod
    def _session_name(agent: AgentSlot) -> str:
        if agent.tmux_session is None:
            raise ValueError(f"agent slot {agent.number} has no tmux_session")
        return agent.tmux_session

    @staticmethod
    def _launch_directory(agent: AgentSlot) -> Path:
        directory = agent.worktree_path or agent.project_path
        if directory is None:
            raise ValueError(
                f"agent slot {agent.number} has no worktree_path or project_path"
            )
        if not directory.is_absolute():
            raise ValueError(
                f"agent slot {agent.number} launch directory must be an absolute path"
            )
        return directory
