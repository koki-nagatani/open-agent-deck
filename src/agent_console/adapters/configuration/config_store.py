import os
from importlib.resources import files
from pathlib import Path

CONFIG_DIRECTORY_ENVIRONMENT_VARIABLE = "AGENT_DECK_CONFIG_DIR"
CONFIG_FILENAMES = ("agents.yaml", "keymap.yaml")


def packaged_configuration_directory() -> Path:
    resource = files("agent_console.resources").joinpath("default")
    return Path(str(resource))


def user_configuration_directory() -> Path:
    override = os.environ.get(CONFIG_DIRECTORY_ENVIRONMENT_VARIABLE)
    if override:
        return Path(override).expanduser()
    return Path.home() / "Library" / "Application Support" / "Open Agent Deck"


def is_complete_configuration(directory: Path) -> bool:
    return all((directory / filename).is_file() for filename in CONFIG_FILENAMES)


def resolve_configuration_directory(explicit: Path | None = None) -> Path:
    if explicit is not None:
        return explicit.expanduser()

    user_directory = user_configuration_directory()
    if os.environ.get(CONFIG_DIRECTORY_ENVIRONMENT_VARIABLE):
        return user_directory
    if is_complete_configuration(user_directory):
        return user_directory
    return packaged_configuration_directory()


def initialize_user_configuration(
    destination: Path | None = None,
    *,
    force: bool = False,
) -> Path:
    target = (destination or user_configuration_directory()).expanduser()
    existing = [name for name in CONFIG_FILENAMES if (target / name).exists()]
    if existing and not force:
        joined = ", ".join(existing)
        raise ValueError(
            f"configuration already exists in {target}: {joined}; use --force to overwrite"
        )

    source = packaged_configuration_directory()
    target.mkdir(parents=True, exist_ok=True)
    for filename in CONFIG_FILENAMES:
        content = (source / filename).read_text(encoding="utf-8")
        (target / filename).write_text(content, encoding="utf-8")
    return target


def initialize_missing_user_configuration(
    destination: Path | None = None,
    *,
    first_run: bool = False,
) -> tuple[Path, tuple[str, ...]]:
    target = (destination or user_configuration_directory()).expanduser()
    source = packaged_configuration_directory()
    target.mkdir(parents=True, exist_ok=True)
    created: list[str] = []
    for filename in CONFIG_FILENAMES:
        path = target / filename
        if path.exists():
            continue
        source_name = (
            "agents.first-run.yaml"
            if first_run and filename == "agents.yaml"
            else filename
        )
        content = (source / source_name).read_text(encoding="utf-8")
        path.write_text(content, encoding="utf-8")
        created.append(filename)
    return target, tuple(created)
