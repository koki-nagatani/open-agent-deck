from dataclasses import dataclass
from pathlib import Path

from agent_console.application.ports.agent_configuration_store import (
    AgentConfigurationStore,
)
from agent_console.application.ports.agent_session_lifecycle import (
    AgentSessionLifecycle,
)
from agent_console.application.ports.configuration import ConfigurationLoader
from agent_console.application.ports.worktree import WorktreeCreator
from agent_console.domain.agent import AgentProvider, AgentSlot


@dataclass(slots=True)
class AgentProvisioner:
    configuration_loader: ConfigurationLoader
    configuration_store: AgentConfigurationStore
    sessions: AgentSessionLifecycle
    worktrees: WorktreeCreator | None = None

    def validate(
        self,
        slot: int,
        provider: AgentProvider,
        project_path: Path,
        *,
        worktree_path: Path | None = None,
        new_worktree_path: Path | None = None,
        branch: str | None = None,
        tmux_session: str | None = None,
    ) -> None:
        with self.configuration_store.locked():
            if not 1 <= slot <= 5:
                raise ValueError("agent slot must be between 1 and 5")
            existing = self.configuration_loader.load().agents[slot - 1]
            if existing.provider is not None:
                raise ValueError(
                    f"agent slot {slot} is already occupied by {existing.provider.value}"
                )
            if worktree_path is not None and new_worktree_path is not None:
                raise ValueError("--worktree and --new-worktree are mutually exclusive")
            if (new_worktree_path is None) != (branch is None):
                raise ValueError("--new-worktree and --branch must be used together")
            project = project_path.expanduser().resolve()
            if not project.is_dir():
                raise ValueError(f"project directory does not exist: {project}")
            if worktree_path is not None:
                worktree = worktree_path.expanduser().resolve()
                if not worktree.is_dir():
                    raise ValueError(f"worktree directory does not exist: {worktree}")
            if new_worktree_path is not None:
                if self.worktrees is None:
                    raise ValueError("worktree creation is unavailable")
                assert branch is not None
                self.worktrees.validate_create(
                    project,
                    new_worktree_path.expanduser().resolve(),
                    branch,
                )
            session = tmux_session or f"agent-{slot}"
            if not session.strip():
                raise ValueError("tmux session name must not be empty")
            self.sessions.validate_create(session, provider, slot)

    def create(
        self,
        slot: int,
        provider: AgentProvider,
        project_path: Path,
        *,
        worktree_path: Path | None = None,
        new_worktree_path: Path | None = None,
        branch: str | None = None,
        tmux_session: str | None = None,
    ) -> AgentSlot:
        with self.configuration_store.locked():
            return self._create_locked(
                slot,
                provider,
                project_path,
                worktree_path=worktree_path,
                new_worktree_path=new_worktree_path,
                branch=branch,
                tmux_session=tmux_session,
            )

    def _create_locked(
        self,
        slot: int,
        provider: AgentProvider,
        project_path: Path,
        *,
        worktree_path: Path | None,
        new_worktree_path: Path | None,
        branch: str | None,
        tmux_session: str | None,
    ) -> AgentSlot:
        if not 1 <= slot <= 5:
            raise ValueError("agent slot must be between 1 and 5")
        existing = self.configuration_loader.load().agents[slot - 1]
        if existing.provider is not None:
            raise ValueError(
                f"agent slot {slot} is already occupied by {existing.provider.value}"
            )

        if worktree_path is not None and new_worktree_path is not None:
            raise ValueError("--worktree and --new-worktree are mutually exclusive")
        if (new_worktree_path is None) != (branch is None):
            raise ValueError("--new-worktree and --branch must be used together")

        project = project_path.expanduser().resolve()
        worktree_source = new_worktree_path or worktree_path
        worktree = worktree_source.expanduser().resolve() if worktree_source else None
        if not project.is_dir():
            raise ValueError(f"project directory does not exist: {project}")
        if new_worktree_path is not None:
            if self.worktrees is None:
                raise ValueError("worktree creation is unavailable")
            self.worktrees.create(project, worktree, branch)
        elif worktree is not None and not worktree.is_dir():
            raise ValueError(f"worktree directory does not exist: {worktree}")
        launch_directory = worktree or project

        session = tmux_session or f"agent-{slot}"
        if not session.strip():
            raise ValueError("tmux session name must not be empty")
        agent = AgentSlot(
            number=slot,
            provider=provider,
            project_path=project,
            worktree_path=worktree,
            tmux_session=session,
        )

        self.sessions.create(session, launch_directory, provider, slot)
        try:
            self.configuration_store.replace_empty_slot(agent)
        except Exception as save_error:
            try:
                self.sessions.stop(session)
            except Exception as cleanup_error:
                raise RuntimeError(
                    f"configuration save failed and tmux cleanup also failed: "
                    f"{cleanup_error}"
                ) from save_error
            raise
        return agent
