import argparse
import json
import os
import shutil
import signal
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from time import sleep
from typing import TextIO

from agent_console.adapters.configuration.config_store import (
    CONFIG_DIRECTORY_ENVIRONMENT_VARIABLE,
    initialize_missing_user_configuration,
    initialize_user_configuration,
    packaged_configuration_directory,
    resolve_configuration_directory,
    user_configuration_directory,
)
from agent_console.adapters.configuration.provider_hook_setup import (
    JsonProviderHookSetup,
)
from agent_console.adapters.configuration.yaml_agent_store import (
    YamlAgentConfigurationStore,
)
from agent_console.adapters.configuration.yaml_loader import YamlConfigurationLoader
from agent_console.adapters.configuration.yaml_setup_store import (
    YamlSetupConfigurationStore,
)
from agent_console.adapters.device.raw_hid_protocol import (
    ControlProfile,
    DisconnectedBehavior,
    StateSnapshot,
    qmk_keycode_for_name,
    semantic_action_for_name,
)
from agent_console.adapters.device.raw_hid_transport import (
    DeviceIdentity,
    RawHidTransport,
    RawHidTransportError,
)
from agent_console.adapters.input.keymap import Keymap
from agent_console.adapters.input.quartz_keyboard import QuartzKeyboardInput
from agent_console.adapters.input.semantic_actions import (
    KeyboardAndSemanticActionDecoder,
    SemanticActionDecoder,
)
from agent_console.adapters.input.stdin_input import StdinConsoleInput
from agent_console.adapters.output.console_led import ConsoleLedOutput
from agent_console.adapters.output.console_reporter import ConsoleBridgeReporter
from agent_console.adapters.output.console_session import ConsoleSessionOutput
from agent_console.adapters.output.git_worktree import GitWorktreeAdapter
from agent_console.adapters.output.macos_sound import MacOSSoundOutput
from agent_console.adapters.output.raw_hid_led import RawHidLedOutput
from agent_console.adapters.output.tmux_session import TmuxSessionAdapter
from agent_console.adapters.providers.bridge_control import (
    BridgeControlClient,
    configuration_identity,
)
from agent_console.adapters.providers.claude_hooks import (
    ClaudeHookDecoder,
    ClaudeHookRelay,
)
from agent_console.adapters.providers.codex_hooks import (
    CodexHookDecoder,
    CodexHookRelay,
)
from agent_console.adapters.providers.provider_hooks import ProviderHookServer
from agent_console.adapters.service.launchd import LaunchdServiceAdapter
from agent_console.adapters.service.macos_diagnostics import MacOSDiagnosticProbe
from agent_console.adapters.service.macos_setup import MacOSSetupAssistant
from agent_console.adapters.service.macos_terminal import (
    MacOSTerminalLauncher,
    WezTermLauncher,
)
from agent_console.adapters.service.tmux_client_monitor import TmuxClientMonitor
from agent_console.application.agent_manager import AgentManager
from agent_console.application.agent_provisioner import AgentProvisioner
from agent_console.application.agent_registry import AgentRegistry
from agent_console.application.agent_session_manager import AgentSessionManager
from agent_console.application.bridge import Bridge
from agent_console.application.diagnostics import DiagnosticStatus, Doctor
from agent_console.application.event_router import EventRouter
from agent_console.application.ports.agent_session_lifecycle import (
    AgentSessionLifecycle,
)
from agent_console.application.ports.provider_hook_setup import ProviderHookSetup
from agent_console.application.ports.session_output import SessionOutput
from agent_console.application.ports.terminal_launcher import TerminalLauncher
from agent_console.domain.agent import AgentProvider, AgentState


def port_number(value: str) -> int:
    try:
        port = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("port must be an integer") from error
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("port must be between 1 and 65535")
    return port


def usb_identifier(value: str) -> int:
    try:
        identifier = int(value, 0)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "USB identifier must be an integer such as 0x8884"
        ) from error
    if not 0 <= identifier <= 0xFFFF:
        raise argparse.ArgumentTypeError("USB identifier must fit in 16 bits")
    return identifier


def _interrupt_bridge(_signum: int, _frame: object) -> None:
    raise KeyboardInterrupt


def active_executable_path(argument_zero: str | None = None) -> Path:
    value = argument_zero or sys.argv[0]
    candidate = Path(value).expanduser()
    if candidate.is_absolute() or candidate.parent != Path("."):
        return candidate.resolve()
    resolved = shutil.which(value)
    if resolved is None:
        raise ValueError(f"agent-console executable was not found on PATH: {value}")
    return Path(resolved).resolve()


@contextmanager
def console_activity(message: str, output_stream: TextIO = sys.stdout):
    is_terminal = bool(getattr(output_stream, "isatty", lambda: False)())
    if not is_terminal:
        print(f"{message}...", file=output_stream, flush=True)
        yield
        return

    stopped = threading.Event()
    frames = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

    def animate() -> None:
        index = 0
        while not stopped.wait(0.1):
            print(
                f"\r{frames[index % len(frames)]} {message}",
                end="",
                file=output_stream,
                flush=True,
            )
            index += 1

    worker = threading.Thread(target=animate, daemon=True)
    print(f"\r{frames[0]} {message}", end="", file=output_stream, flush=True)
    worker.start()
    try:
        yield
    except BaseException:
        stopped.set()
        worker.join()
        print(f"\r✗ {message}\033[K", file=output_stream, flush=True)
        raise
    else:
        stopped.set()
        worker.join()
        print(f"\r✓ {message}\033[K", file=output_stream, flush=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Open Agent Deck bridge")
    commands = parser.add_subparsers(dest="command", required=True)

    config = commands.add_parser("config", help="manage user configuration")
    config_commands = config.add_subparsers(dest="config_command", required=True)

    config_init = config_commands.add_parser(
        "init", help="create an editable user configuration from the defaults"
    )
    config_init.add_argument("--config-dir", type=Path)
    config_init.add_argument(
        "--force",
        action="store_true",
        help="overwrite existing configuration files",
    )
    config_commands.add_parser("path", help="print the user configuration path")

    doctor = commands.add_parser(
        "doctor", help="diagnose local Open Agent Deck installation and setup"
    )
    doctor.add_argument("--config-dir", type=Path)
    doctor.add_argument("--hook-port", type=port_number, default=8765)

    accessibility = commands.add_parser(
        "accessibility", help="inspect macOS Accessibility permission"
    )
    accessibility_commands = accessibility.add_subparsers(
        dest="accessibility_command", required=True
    )
    accessibility_commands.add_parser(
        "check", help="check permission in a fresh process"
    )

    setup = commands.add_parser(
        "setup", help="initialize configuration and install the macOS service"
    )
    setup.add_argument("--config-dir", type=Path)
    setup.add_argument(
        "--terminal",
        choices=("terminal", "wezterm"),
        help="terminal application; prompts when omitted",
    )
    setup.add_argument(
        "--default-provider",
        choices=tuple(provider.value for provider in AgentProvider),
        help="provider used by agent create when --provider is omitted",
    )
    setup.add_argument("--hook-port", type=port_number, default=8765)
    setup.add_argument(
        "--raw-hid",
        choices=("enabled", "disabled"),
        help="Handyman Raw HID output/input; prompts when omitted",
    )

    simulate = commands.add_parser("simulate", help="simulate console key input")
    simulate.add_argument(
        "keys",
        nargs="+",
        help="keyboard keys to simulate in order, for example F15 Shift+F14",
    )

    start = commands.add_parser("start", help="run the bridge until input closes")
    start.add_argument(
        "--config-dir",
        type=Path,
        help=(
            "configuration directory; overrides "
            f"{CONFIG_DIRECTORY_ENVIRONMENT_VARIABLE} and the user configuration"
        ),
    )
    start.add_argument(
        "--input",
        choices=("stdin", "keyboard", "device"),
        default="stdin",
        help="input source (default: stdin)",
    )
    start.add_argument(
        "--show-keycodes",
        action="store_true",
        help="print unmapped macOS keycodes for keyboard setup",
    )
    start.add_argument(
        "--session-output",
        choices=("console", "tmux"),
        default="console",
        help="output adapter for host actions (default: console)",
    )
    start.add_argument(
        "--hook-port",
        "--claude-hook-port",
        dest="hook_port",
        type=port_number,
        help="listen on localhost for Claude Code and Codex hooks",
    )
    simulate.add_argument(
        "--config-dir",
        type=Path,
        help=(
            "configuration directory; overrides "
            f"{CONFIG_DIRECTORY_ENVIRONMENT_VARIABLE} and the user configuration"
        ),
    )

    tmux = commands.add_parser("tmux", help="operate tmux sessions")
    tmux_commands = tmux.add_subparsers(dest="tmux_command", required=True)
    tmux_attach = tmux_commands.add_parser(
        "attach", help="attach or switch the current terminal to a named tmux session"
    )
    tmux_attach.add_argument("session", help="exact tmux session name")

    open_terminal = commands.add_parser(
        "open", help="open Terminal attached to the Deck tmux session"
    )
    open_terminal.add_argument(
        "--session",
        default="deck",
        help="display tmux session to create or reuse (default: deck)",
    )
    open_terminal.add_argument(
        "--terminal",
        choices=("terminal", "wezterm"),
        help="terminal application; overrides configured preference",
    )
    open_terminal.add_argument("--config-dir", type=Path)
    open_terminal.add_argument("--hook-port", type=port_number, default=8765)

    codex = commands.add_parser("codex", help="integrate Codex lifecycle hooks")
    codex_commands = codex.add_subparsers(dest="codex_command", required=True)
    codex_hook = codex_commands.add_parser(
        "hook", help="relay one Codex command-hook event to the bridge"
    )
    codex_hook.add_argument(
        "--slot",
        type=int,
        help="Agent slot; defaults to AGENT_DECK_SLOT from a Deck-launched provider",
    )
    codex_hook.add_argument("--port", type=port_number, default=8765)

    claude = commands.add_parser("claude", help="integrate Claude Code lifecycle hooks")
    claude_commands = claude.add_subparsers(dest="claude_command", required=True)
    claude_hook = claude_commands.add_parser(
        "hook", help="relay one Claude Code command-hook event to the bridge"
    )
    claude_hook.add_argument(
        "--slot",
        type=int,
        help="Agent slot; defaults to AGENT_DECK_SLOT from a Deck-launched provider",
    )
    claude_hook.add_argument("--port", type=port_number, default=8765)

    service = commands.add_parser("service", help="manage the macOS background bridge")
    service_commands = service.add_subparsers(dest="service_command", required=True)
    service_install = service_commands.add_parser(
        "install", help="install and start the per-user launchd service"
    )
    service_install.add_argument("--config-dir", type=Path)
    service_install.add_argument("--hook-port", type=port_number, default=8765)
    service_install.add_argument(
        "--force",
        action="store_true",
        help="replace an existing service definition",
    )
    for name, help_text in (
        ("start", "start an installed bridge service"),
        ("stop", "stop the bridge service without uninstalling it"),
        ("restart", "restart the bridge service"),
        ("status", "show whether the bridge service is running"),
        ("logs", "show bridge log file locations"),
        ("uninstall", "stop and remove the launchd service definition"),
    ):
        service_commands.add_parser(name, help=help_text)

    agent = commands.add_parser("agent", help="manage configured Agent sessions")
    agent_commands = agent.add_subparsers(dest="agent_command", required=True)
    agent_create = agent_commands.add_parser(
        "create", help="assign an empty slot and launch its tmux session"
    )
    agent_create.add_argument("slot", type=int, choices=range(1, 6))
    agent_create.add_argument(
        "--provider",
        choices=tuple(provider.value for provider in AgentProvider),
        help="provider (default: setup preference)",
    )
    agent_create.add_argument(
        "--project",
        type=Path,
        help="project directory (default: current working directory)",
    )
    worktree_group = agent_create.add_mutually_exclusive_group()
    worktree_group.add_argument("--worktree", type=Path)
    worktree_group.add_argument("--new-worktree", type=Path)
    agent_create.add_argument("--branch")
    agent_create.add_argument("--session")
    agent_create.add_argument("--config-dir", type=Path)
    agent_create.add_argument("--hook-port", type=port_number, default=8765)
    agent_create.add_argument(
        "--hook-setup",
        choices=("ask", "install", "skip"),
        default="ask",
        help="configure the provider's shared dynamic hook (default: ask)",
    )
    for name, help_text in (
        ("start", "launch a configured Agent whose session is absent"),
        ("focus", "attach or switch to a configured Agent session"),
        ("show", "show the Agent window in a configured session"),
        ("stop", "terminate a configured Agent's tmux session"),
        ("remove", "clear a stopped Agent's slot assignment"),
    ):
        agent_command = agent_commands.add_parser(name, help=help_text)
        agent_command.add_argument("slot", type=int, choices=range(1, 6))
        agent_command.add_argument("--config-dir", type=Path)
        if name == "remove":
            agent_command.add_argument("--hook-port", type=port_number, default=8765)
    agent_list = agent_commands.add_parser("list", help="list all configured slots")
    agent_list.add_argument("--config-dir", type=Path)

    device = commands.add_parser("device", help="diagnose a Raw HID device")
    device_commands = device.add_subparsers(dest="device_command", required=True)
    for name, help_text in (
        ("info", "read Open Agent protocol and firmware information"),
        ("snapshot", "send one five-slot LED state snapshot"),
    ):
        device_command = device_commands.add_parser(name, help=help_text)
        device_command.add_argument("--vendor-id", type=usb_identifier, default=0x8884)
        device_command.add_argument("--product-id", type=usb_identifier, default=0x0908)
        device_command.add_argument("--usage-page", type=usb_identifier, default=0xFF60)
        device_command.add_argument("--usage-id", type=usb_identifier, default=0x61)
        device_command.add_argument("--serial")
    device_snapshot = device_commands.choices["snapshot"]
    device_snapshot.add_argument("--selected", type=int, choices=range(1, 6))
    device_snapshot.add_argument(
        "states",
        nargs=5,
        choices=tuple(state.value for state in AgentState),
        metavar="STATE",
    )
    return parser


def run_simulation(keys: Sequence[str], config_directory: Path | None) -> None:
    resolved_directory = resolve_configuration_directory(config_directory)
    configuration = YamlConfigurationLoader(resolved_directory).load()
    registry = AgentRegistry.from_slots(configuration.agents)
    manager = AgentManager(
        registry=registry,
        led_output=ConsoleLedOutput(),
        session_output=ConsoleSessionOutput(),
    )
    keymap = Keymap(dict(configuration.keys))
    router = EventRouter(manager)
    for key in keys:
        router.route(keymap.event_for_key(key))
    print(f"Selected agent: {manager.selected_agent}")


def run_bridge(
    config_directory: Path | None,
    *,
    input_mode: str = "stdin",
    show_keycodes: bool = False,
    session_output_mode: str = "console",
    hook_port: int | None = None,
    input_stream: TextIO = sys.stdin,
    output_stream: TextIO = sys.stdout,
) -> None:
    if show_keycodes and input_mode != "keyboard":
        raise ValueError("--show-keycodes requires --input keyboard")
    resolved_directory = resolve_configuration_directory(config_directory)
    configuration_loader = YamlConfigurationLoader(resolved_directory)
    configuration = configuration_loader.load()
    control_profiles = tuple(
        ControlProfile(
            profile_id=index,
            qmk_keycode=qmk_keycode_for_name(control.key),
            action=semantic_action_for_name(control.action),
            disconnected_behavior=(
                DisconnectedBehavior.KEYBOARD
                if control.disconnected_behavior == "keyboard"
                else DisconnectedBehavior.NO_OP
            ),
            led_index=control.led.index,
            available_color=control.led.available_color,
            feedback_color=control.led.feedback_color,
            feedback_duration_ms=control.led.feedback_duration_ms,
        )
        for index, control in enumerate(configuration.controls)
    )
    if input_mode == "device" and not configuration.raw_hid.enabled:
        raise ValueError("--input device requires device.raw_hid.enabled: true")
    terminal_launcher = (
        WezTermLauncher()
        if configuration.terminal.application == "wezterm"
        else MacOSTerminalLauncher()
    )
    session_output: SessionOutput = (
        TmuxSessionAdapter(
            attach_outside_tmux=False,
            terminal_application=configuration.terminal.application,
            terminal_launcher=terminal_launcher,
        )
        if session_output_mode == "tmux"
        else ConsoleSessionOutput(output_stream)
    )
    agent_focus = (
        AgentSessionManager(
            configuration_loader=configuration_loader,
            configuration_store=YamlAgentConfigurationStore(resolved_directory),
            sessions=session_output,
            allow_auto_start=(
                resolved_directory.resolve()
                != packaged_configuration_directory().resolve()
            ),
        )
        if session_output_mode == "tmux"
        else None
    )
    raw_hid_output = (
        RawHidLedOutput(
            DeviceIdentity(
                vendor_id=configuration.raw_hid.vendor_id,
                product_id=configuration.raw_hid.product_id,
                usage_page=configuration.raw_hid.usage_page,
                usage_id=configuration.raw_hid.usage_id,
                serial_number=configuration.raw_hid.serial_number,
            ),
            reporter=lambda message: print(message, file=output_stream),
            control_profiles=() if show_keycodes else control_profiles,
        )
        if configuration.raw_hid.enabled
        else None
    )
    manager = AgentManager(
        registry=AgentRegistry.from_slots(configuration.agents),
        led_output=raw_hid_output or ConsoleLedOutput(output_stream),
        session_output=session_output,
        notification_output=(
            MacOSSoundOutput(Path(configuration.sound.completed).expanduser())
            if configuration.sound.enabled and sys.platform == "darwin"
            else None
        ),
        agent_focus=agent_focus,
    )
    if input_mode == "device":
        if raw_hid_output is None:
            raise ValueError("--input device requires Raw HID output")
        input_source = raw_hid_output
        decoder = SemanticActionDecoder()
        input_hint = "Monitoring device controls; press Ctrl-C to stop."
    elif input_mode == "keyboard":
        input_source = QuartzKeyboardInput(
            configured_keys=configuration.keys,
            custom_keycodes=configuration_loader.load_macos_keycodes(),
            show_keycodes=show_keycodes,
            additional_events=(
                raw_hid_output.drain_actions
                if raw_hid_output is not None and control_profiles and not show_keycodes
                else None
            ),
        )
        input_hint = "Monitoring global keys; press Ctrl-C to stop."
        decoder = KeyboardAndSemanticActionDecoder(Keymap(dict(configuration.keys)))
    else:
        input_source = StdinConsoleInput(input_stream)
        input_hint = "Enter one key per line; press Ctrl-D to stop."
        decoder = Keymap(dict(configuration.keys))
    hook_server = (
        ProviderHookServer(
            decoders={
                "claude": ClaudeHookDecoder(),
                "codex": CodexHookDecoder(),
            },
            state_sinks={
                "claude": lambda slot, state: manager.update_state(
                    slot,
                    state,
                    expected_provider=AgentProvider.CLAUDE,
                ),
                "codex": lambda slot, state: manager.update_state(
                    slot,
                    state,
                    expected_provider=AgentProvider.CODEX,
                ),
            },
            port=hook_port,
            selection_clearer=manager.clear_selection,
            configuration_reloader=lambda: manager.reload_slots(
                configuration_loader.load().agents
            ),
            configuration_identity=configuration_identity(resolved_directory),
        )
        if hook_port is not None
        else None
    )
    tmux_client_monitor = (
        TmuxClientMonitor(
            on_last_detached=manager.clear_selection,
            reporter=lambda message: print(message, file=output_stream),
        )
        if session_output_mode == "tmux"
        else None
    )
    try:
        if raw_hid_output is not None:
            raw_hid_output.start()
        if hook_server is not None:
            hook_server.start()
            print(
                f"Provider hooks listening on http://127.0.0.1:"
                f"{hook_server.bound_port}/hooks/<provider>/<slot>",
                file=output_stream,
            )
        if tmux_client_monitor is not None:
            tmux_client_monitor.start()
        Bridge(
            input_source=input_source,
            decoder=decoder,
            router=EventRouter(manager),
            reporter=ConsoleBridgeReporter(output_stream, input_hint),
        ).run()
    finally:
        if tmux_client_monitor is not None:
            tmux_client_monitor.close()
        if hook_server is not None:
            hook_server.stop()
        if raw_hid_output is not None:
            raw_hid_output.close()


def main(arguments: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(line_buffering=True)
    parser = build_parser()
    args = parser.parse_args(arguments)
    try:
        match (args.command, getattr(args, "config_command", None)):
            case ("config", "init"):
                destination = initialize_user_configuration(
                    args.config_dir,
                    force=args.force,
                )
                print(destination)
            case ("config", "path"):
                print(user_configuration_directory())
            case ("doctor", _):
                return run_doctor(args.config_dir, hook_port=args.hook_port)
            case ("accessibility", _):
                granted = MacOSSetupAssistant().accessibility_granted()
                print(
                    "Accessibility permission: "
                    + ("granted" if granted else "not granted")
                )
                return 0 if granted else 1
            case ("setup", _):
                return run_setup(
                    config_directory=args.config_dir,
                    terminal=args.terminal,
                    default_provider=args.default_provider,
                    raw_hid=args.raw_hid,
                    hook_port=args.hook_port,
                )
            case ("simulate", _):
                run_simulation(args.keys, args.config_dir)
            case ("start", _):
                if (
                    args.input == "keyboard"
                    and sys.platform == "darwin"
                    and not MacOSSetupAssistant().accessibility_granted()
                ):
                    print(
                        "Accessibility is not granted; the bridge stayed stopped "
                        "before enabling Raw HID.",
                        file=sys.stderr,
                    )
                    return 0
                previous_sigterm = signal.getsignal(signal.SIGTERM)
                signal.signal(signal.SIGTERM, _interrupt_bridge)
                try:
                    run_bridge(
                        args.config_dir,
                        input_mode=args.input,
                        show_keycodes=args.show_keycodes,
                        session_output_mode=args.session_output,
                        hook_port=args.hook_port,
                    )
                except KeyboardInterrupt:
                    print("Bridge interrupted.", file=sys.stderr)
                    return 130
                finally:
                    signal.signal(signal.SIGTERM, previous_sigterm)
            case ("tmux", _):
                if args.tmux_command == "attach":
                    run_tmux_attach(args.session)
            case ("open", _):
                run_open_terminal(
                    args.session,
                    terminal=args.terminal,
                    config_directory=args.config_dir,
                    hook_port=args.hook_port,
                )
            case ("codex", _):
                if args.codex_command == "hook":
                    run_codex_hook(args.slot, args.port)
            case ("claude", _):
                if args.claude_command == "hook":
                    run_claude_hook(args.slot, args.port)
            case ("service", _):
                run_service_command(
                    args.service_command,
                    config_directory=getattr(args, "config_dir", None),
                    hook_port=getattr(args, "hook_port", 8765),
                    force=getattr(args, "force", False),
                )
            case ("agent", _):
                if args.agent_command == "create":
                    run_agent_create(
                        args.slot,
                        AgentProvider(args.provider) if args.provider else None,
                        args.project,
                        worktree_path=args.worktree,
                        new_worktree_path=args.new_worktree,
                        branch=args.branch,
                        tmux_session=args.session,
                        config_directory=args.config_dir,
                        hook_setup_mode=args.hook_setup,
                        hook_port=args.hook_port,
                    )
                elif args.agent_command == "start":
                    run_agent_start(args.slot, config_directory=args.config_dir)
                elif args.agent_command == "focus":
                    run_agent_focus(args.slot, config_directory=args.config_dir)
                elif args.agent_command == "show":
                    run_agent_show(args.slot, config_directory=args.config_dir)
                elif args.agent_command == "stop":
                    run_agent_stop(args.slot, config_directory=args.config_dir)
                elif args.agent_command == "remove":
                    run_agent_remove(
                        args.slot,
                        config_directory=args.config_dir,
                        hook_port=args.hook_port,
                    )
                elif args.agent_command == "list":
                    run_agent_list(config_directory=args.config_dir)
            case ("device", _):
                identity = DeviceIdentity(
                    vendor_id=args.vendor_id,
                    product_id=args.product_id,
                    usage_page=args.usage_page,
                    usage_id=args.usage_id,
                    serial_number=args.serial,
                )
                if args.device_command == "info":
                    run_device_info(identity)
                elif args.device_command == "snapshot":
                    run_device_snapshot(
                        identity,
                        selected_slot=args.selected,
                        states=tuple(AgentState(state) for state in args.states),
                    )
            case _:
                parser.error("unknown command")
    except (ValueError, RawHidTransportError) as error:
        parser.error(str(error))
    return 0


def run_tmux_attach(
    session: str,
    session_output: SessionOutput | None = None,
) -> None:
    (session_output or TmuxSessionAdapter()).focus(session)


def run_doctor(
    config_directory: Path | None = None,
    *,
    hook_port: int = 8765,
    doctor: Doctor | None = None,
    executable: Path | None = None,
    output_stream: TextIO = sys.stdout,
    excluded_checks: frozenset[str] = frozenset(),
) -> int:
    resolved = resolve_configuration_directory(config_directory)
    with console_activity("Running setup diagnostics", output_stream):
        checks = (
            doctor
            or Doctor(
                MacOSDiagnosticProbe(
                    bridge_health_checker=BridgeControlClient(
                        hook_port, timeout_seconds=0.2
                    ).health
                )
            )
        ).run(
            resolved,
            executable or active_executable_path(),
        )
    checks = tuple(check for check in checks if check.name not in excluded_checks)
    for check in checks:
        print(f"[{check.status}] {check.name}: {check.detail}", file=output_stream)
        if check.remedy is not None:
            print(f"       Fix: {check.remedy}", file=output_stream)
    failures = sum(check.status is DiagnosticStatus.FAIL for check in checks)
    warnings = sum(check.status is DiagnosticStatus.WARN for check in checks)
    print(
        f"Doctor summary: {failures} failed, {warnings} warning(s).",
        file=output_stream,
    )
    return 1 if failures else 0


def run_setup(
    *,
    config_directory: Path | None = None,
    terminal: str | None = None,
    default_provider: str | None = None,
    raw_hid: str | None = None,
    hook_port: int = 8765,
    input_stream: TextIO = sys.stdin,
    output_stream: TextIO = sys.stdout,
    service: LaunchdServiceAdapter | None = None,
    doctor: Doctor | None = None,
    executable: Path | None = None,
    setup_assistant: MacOSSetupAssistant | None = None,
    sleeper: Callable[[float], None] = sleep,
) -> int:
    destination = (config_directory or user_configuration_directory()).expanduser()
    symlinked = [
        name
        for name in ("agents.yaml", "keymap.yaml", "setup.yaml")
        if (destination / name).is_symlink()
    ]
    if symlinked:
        raise ValueError(
            "setup does not modify symlinked configuration files: "
            + ", ".join(symlinked)
        )
    store = YamlAgentConfigurationStore(destination)
    current_configuration = (
        YamlConfigurationLoader(destination).load()
        if all(
            (destination / name).is_file() for name in ("agents.yaml", "keymap.yaml")
        )
        else None
    )
    current_terminal = (
        current_configuration.terminal.application
        if current_configuration
        else "terminal"
    )
    current_raw_hid = (
        current_configuration.raw_hid.enabled if current_configuration else True
    )
    current_provider = (
        current_configuration.default_provider.value
        if current_configuration
        else AgentProvider.CODEX.value
    )
    prompted = terminal is None or raw_hid is None
    selected_terminal = terminal
    if selected_terminal is None:
        default_choice = "2" if current_terminal == "wezterm" else "1"
        print(
            "Terminal application [1: macOS Terminal, 2: WezTerm] "
            f"(default {default_choice}): ",
            end="",
            file=output_stream,
            flush=True,
        )
        answer = input_stream.readline()
        if answer == "":
            raise ValueError(
                "setup requires an interactive terminal or explicit "
                "--terminal terminal|wezterm"
            )
        choice = answer.strip() or default_choice
        choices = {"1": "terminal", "2": "wezterm"}
        if choice not in choices:
            raise ValueError("terminal selection must be 1 or 2")
        selected_terminal = choices[choice]

    selected_provider = default_provider or current_provider
    if selected_provider not in {
        AgentProvider.CODEX.value,
        AgentProvider.CLAUDE.value,
    }:
        raise ValueError("default provider must be codex or claude")
    if default_provider is None and prompted:
        default_choice = "2" if current_provider == AgentProvider.CLAUDE.value else "1"
        print(
            "Default Agent provider [1: Codex, 2: Claude Code] "
            f"(default {default_choice}): ",
            end="",
            file=output_stream,
            flush=True,
        )
        answer = input_stream.readline()
        if answer == "":
            raise ValueError(
                "setup requires interactive provider selection or explicit "
                "--default-provider codex|claude"
            )
        choice = answer.strip() or default_choice
        choices = {"1": AgentProvider.CODEX.value, "2": AgentProvider.CLAUDE.value}
        if choice not in choices:
            raise ValueError("provider selection must be 1 or 2")
        selected_provider = choices[choice]

    raw_hid_enabled = current_raw_hid
    selected_device = None
    assistant = setup_assistant or MacOSSetupAssistant()
    if raw_hid is None:
        while True:
            with console_activity("Detecting compatible devices", output_stream):
                devices = assistant.discover_raw_hid_devices()
            if devices:
                identities = [
                    (
                        device.vendor_id,
                        device.product_id,
                        device.usage_page,
                        device.usage_id,
                        device.serial_number,
                    )
                    for device in devices
                ]
                if len(set(identities)) != len(identities):
                    raise ValueError(
                        "multiple Deck devices have the same identity; flash a "
                        "unique firmware serial number before setup"
                    )
                print("\nSelect an Open Agent Deck device:", file=output_stream)
                for index, device in enumerate(devices, start=1):
                    serial = (
                        f", serial {device.display_serial}"
                        if device.display_serial
                        else ""
                    )
                    print(
                        f"  {index}. {device.name} "
                        f"({device.vendor_id:04x}:{device.product_id:04x}{serial})",
                        file=output_stream,
                    )
                print("  0. Continue without a Deck device", file=output_stream)
                print("Device (default 1): ", end="", file=output_stream, flush=True)
                answer = input_stream.readline()
                if answer == "":
                    raise ValueError(
                        "setup requires interactive device selection or explicit "
                        "--raw-hid enabled|disabled"
                    )
                choice = answer.strip() or "1"
                if choice == "0":
                    raw_hid_enabled = False
                    break
                try:
                    selection = int(choice)
                except ValueError:
                    raise ValueError("device selection is out of range") from None
                if not 1 <= selection <= len(devices):
                    raise ValueError("device selection is out of range")
                selected_device = devices[selection - 1]
                try:
                    with console_activity(
                        "Verifying Open Agent Deck protocol", output_stream
                    ):
                        assistant.verify_device(selected_device)
                except Exception as error:
                    print(f"Device verification failed: {error}", file=output_stream)
                    print(
                        "Close Remap or reconnect the device, then try again.",
                        file=output_stream,
                    )
                    selected_device = None
                    continue
                raw_hid_enabled = True
                break

            print("No compatible Open Agent Deck device was found.", file=output_stream)
            print(
                "Connect the flashed Handyman, then choose retry.",
                file=output_stream,
            )
            print(
                "Retry [r], continue without device [c], or cancel [q]: ",
                end="",
                file=output_stream,
                flush=True,
            )
            answer = input_stream.readline()
            if answer == "":
                raise ValueError("device selection requires interactive input")
            choice = answer.strip().lower()
            if choice in {"r", "retry"}:
                continue
            if choice in {"c", "continue"}:
                raw_hid_enabled = False
                break
            if choice in {"q", "quit", "cancel"}:
                print("Setup cancelled; no changes were made.", file=output_stream)
                return 0
            raise ValueError("device choice must be retry, continue, or cancel")
    else:
        raw_hid_enabled = raw_hid == "enabled"

    if prompted:
        print("\nSetup summary:", file=output_stream)
        print(f"  Terminal: {selected_terminal}", file=output_stream)
        print(f"  Default provider: {selected_provider}", file=output_stream)
        print(
            "  Device: "
            + (selected_device.name if selected_device else "none (disabled)"),
            file=output_stream,
        )
        print("  Background service: install or refresh", file=output_stream)
        print("Continue? [Y/n]: ", end="", file=output_stream, flush=True)
        answer = input_stream.readline()
        if answer == "":
            raise ValueError("setup confirmation requires interactive input")
        normalized = answer.strip().lower()
        if normalized in {"n", "no"}:
            print("Setup cancelled; no changes were made.", file=output_stream)
            return 0
        if normalized not in {"", "y", "yes"}:
            raise ValueError("setup confirmation must be yes or no")

    active_executable = executable or active_executable_path()

    with store.locked():
        _, created = initialize_missing_user_configuration(destination, first_run=True)
        YamlConfigurationLoader(destination).load()
    if created:
        print(
            f"Initialized configuration: {destination} ({', '.join(created)})",
            file=output_stream,
        )
    else:
        print(f"Using existing configuration: {destination}", file=output_stream)

    manager = service or LaunchdServiceAdapter(active_executable)
    accessibility_restart_pending = not assistant.accessibility_granted()
    preferences = YamlSetupConfigurationStore(destination)
    previous_preferences = preferences.snapshot()
    preferences.write(
        terminal=selected_terminal,
        default_provider=selected_provider,
        raw_hid_enabled=raw_hid_enabled,
        raw_hid_device=selected_device,
    )
    try:
        with console_activity("Installing background service", output_stream):
            manager.install(
                destination,
                hook_port=hook_port,
                force=True,
                start=False,
            )
    except Exception:
        preferences.restore(previous_preferences)
        raise
    with console_activity(
        "Waiting for Handyman keyboard control to be released", output_stream
    ):
        sleeper(3.1)
    print(
        "Open Agent Deck service installed and left stopped until the explicit "
        "start step.",
        file=output_stream,
    )
    print(f"Terminal application: {selected_terminal}", file=output_stream)
    print(f"Default Agent provider: {selected_provider}", file=output_stream)
    print(
        f"Handyman Raw HID: {'enabled' if raw_hid_enabled else 'disabled'}",
        file=output_stream,
    )

    if accessibility_restart_pending and prompted:
        print(
            "\nmacOS Accessibility permission is required for global keys.",
            file=output_stream,
        )
        print(f"Allow this executable:\n  {active_executable}", file=output_stream)
        print(
            "Open Accessibility settings now? [Y/n]: ",
            end="",
            file=output_stream,
            flush=True,
        )
        answer = input_stream.readline()
        if answer == "":
            print(
                "Accessibility setup skipped; configure it later in System Settings.",
                file=output_stream,
            )
            answer = "no"
        normalized = answer.strip().lower()
        if normalized not in {"n", "no"}:
            assistant.open_accessibility_settings()
            print(
                "Accessibility does not add the executable automatically.\n"
                "  1. Click + in the Accessibility list.\n"
                "  2. Press Command+Shift+G in the file picker.\n"
                "  3. Paste this path and choose Open:\n"
                f"     {active_executable}\n"
                "  4. Enable agent-console in the Accessibility list.\n"
                "Return here and press Enter after recording the permission "
                "(or type skip). The service starts in the next step: ",
                end="",
                file=output_stream,
                flush=True,
            )
            answer = input_stream.readline()
            if answer == "":
                print(
                    "Accessibility recheck skipped; configure it later.",
                    file=output_stream,
                )
                answer = "skip"
            if answer.strip().lower() not in {"s", "skip"}:
                print(
                    "Accessibility registration recorded. The service remains "
                    "stopped until `agent-console service start` is run.",
                    file=output_stream,
                )
    elif accessibility_restart_pending:
        print(
            "Accessibility is not granted. Non-interactive setup left the "
            "background service stopped; grant access and rerun setup.",
            file=output_stream,
        )
    print("\nSetup diagnostics:", file=output_stream)
    while True:
        status = run_doctor(
            destination,
            hook_port=hook_port,
            doctor=doctor,
            executable=active_executable,
            output_stream=output_stream,
            excluded_checks=frozenset({"accessibility", "service"}),
        )
        if not status or not prompted:
            break
        print(
            "\nSetup needs attention. Follow the Fix instructions above.",
            file=output_stream,
        )
        print(
            "After making the changes, press Enter to run Doctor again "
            "(or type skip): ",
            end="",
            file=output_stream,
            flush=True,
        )
        answer = input_stream.readline()
        if answer == "" or answer.strip().lower() in {"s", "skip"}:
            print(
                "Doctor recheck skipped; unresolved items can be checked later.",
                file=output_stream,
            )
            break
        print("\nRechecking setup diagnostics:", file=output_stream)
    print("\nNext steps:", file=output_stream)
    print(
        "  1. Start the background service: agent-console service start",
        file=output_stream,
    )
    print("  2. Open the Deck terminal: agent-console open", file=output_stream)
    print("  3. Create the first Agent, for example:", file=output_stream)
    print(
        "     cd /absolute/path/to/project && agent-console agent create 1",
        file=output_stream,
    )
    print("  4. Open provider /hooks and trust the Deck hook.", file=output_stream)
    if status:
        print(
            "Resolve the FAIL items above, then rerun: agent-console doctor",
            file=output_stream,
        )
    else:
        print(
            "Setup complete. Start the service with: agent-console service start",
            file=output_stream,
        )
    return status


def run_open_terminal(
    session: str = "deck",
    *,
    terminal: str | None = None,
    config_directory: Path | None = None,
    hook_port: int = 8765,
    launcher: TerminalLauncher | None = None,
    control: BridgeControlClient | None = None,
    executable: Path | None = None,
) -> None:
    if launcher is None:
        application = terminal
        if application is None:
            resolved = resolve_configuration_directory(config_directory)
            application = YamlConfigurationLoader(resolved).load().terminal.application
        launcher = (
            WezTermLauncher() if application == "wezterm" else MacOSTerminalLauncher()
        )
    resolved = resolve_configuration_directory(config_directory)
    launcher.open_tmux(
        session,
        status_command=(
            str(executable or active_executable_path()),
            "agent",
            "list",
            "--config-dir",
            str(resolved),
        ),
    )
    (control or BridgeControlClient(hook_port)).clear_selection()


def run_service_command(
    command: str,
    *,
    config_directory: Path | None = None,
    hook_port: int = 8765,
    force: bool = False,
    service: LaunchdServiceAdapter | None = None,
    output_stream: TextIO = sys.stdout,
) -> None:
    manager = service or LaunchdServiceAdapter(active_executable_path())
    if command == "install":
        resolved = resolve_configuration_directory(config_directory)
        if resolved.resolve() == packaged_configuration_directory().resolve():
            raise ValueError(
                "initialize user configuration with: agent-console config init"
            )
        manager.install(resolved, hook_port=hook_port, force=force)
        print("Open Agent Deck service installed and started.", file=output_stream)
    elif command == "start":
        manager.start()
        print("Open Agent Deck service started.", file=output_stream)
    elif command == "stop":
        manager.stop()
        print("Open Agent Deck service stopped.", file=output_stream)
    elif command == "restart":
        manager.restart()
        print("Open Agent Deck service restarted.", file=output_stream)
    elif command == "status":
        state = "running" if manager.is_running() else "stopped"
        print(f"Open Agent Deck service: {state}", file=output_stream)
    elif command == "logs":
        print(manager.stdout_path, file=output_stream)
        print(manager.stderr_path, file=output_stream)
    elif command == "uninstall":
        manager.uninstall()
        print("Open Agent Deck service uninstalled.", file=output_stream)
    else:
        raise ValueError(f"unknown service command: {command}")


def run_agent_create(
    slot: int,
    provider: AgentProvider | None = None,
    project_path: Path | None = None,
    *,
    worktree_path: Path | None = None,
    new_worktree_path: Path | None = None,
    branch: str | None = None,
    tmux_session: str | None = None,
    config_directory: Path | None = None,
    sessions: AgentSessionLifecycle | None = None,
    hook_setup: ProviderHookSetup | None = None,
    hook_setup_mode: str = "ask",
    input_stream: TextIO = sys.stdin,
    output_stream: TextIO = sys.stdout,
    hook_port: int = 8765,
    bridge_control: BridgeControlClient | None = None,
) -> None:
    project_path = project_path or Path.cwd()
    resolved = resolve_configuration_directory(config_directory)
    if resolved.resolve() == packaged_configuration_directory().resolve():
        raise ValueError(
            "initialize user configuration with: agent-console config init"
        )
    configuration_loader = YamlConfigurationLoader(resolved)
    provider = provider or configuration_loader.load().default_provider
    provisioner = AgentProvisioner(
        configuration_loader=configuration_loader,
        configuration_store=YamlAgentConfigurationStore(resolved),
        sessions=sessions or TmuxSessionAdapter(),
        worktrees=GitWorktreeAdapter(),
    )
    provisioner.validate(
        slot,
        provider,
        project_path,
        worktree_path=worktree_path,
        new_worktree_path=new_worktree_path,
        branch=branch,
        tmux_session=tmux_session,
    )
    _ensure_provider_hook(
        provider,
        hook_setup or JsonProviderHookSetup(port=hook_port),
        mode=hook_setup_mode,
        input_stream=input_stream,
        output_stream=output_stream,
    )
    agent = provisioner.create(
        slot,
        provider,
        project_path,
        worktree_path=worktree_path,
        new_worktree_path=new_worktree_path,
        branch=branch,
        tmux_session=tmux_session,
    )
    launch_directory = agent.worktree_path or agent.project_path
    print(
        f"Created Agent {agent.number}: {agent.provider.value} in "
        f"{launch_directory} (tmux {agent.tmux_session})",
        file=output_stream,
    )
    if not (bridge_control or BridgeControlClient(hook_port)).reload_configuration(
        resolved
    ):
        print(
            "Warning: Bridge is unavailable; restart the service before using "
            f"Agent {agent.number} from physical controls.",
            file=output_stream,
        )


def _ensure_provider_hook(
    provider: AgentProvider,
    setup: ProviderHookSetup,
    *,
    mode: str,
    input_stream: TextIO,
    output_stream: TextIO,
) -> None:
    if mode not in {"ask", "install", "skip"}:
        raise ValueError("hook setup mode must be ask, install, or skip")
    if not setup.is_configured(provider):
        install = mode == "install"
        if mode == "ask":
            print(
                f"{provider.value} shared dynamic hook is not configured. "
                "Install it? [Y/n] ",
                end="",
                flush=True,
                file=output_stream,
            )
            raw_answer = input_stream.readline()
            if raw_answer == "":
                raise ValueError(
                    "hook setup requires interactive input; pass "
                    "--hook-setup install or --hook-setup skip"
                )
            answer = raw_answer.strip().lower()
            install = answer in {"", "y", "yes"}
        if install:
            path = setup.install(provider)
            print(
                f"Installed {provider.value} hook configuration: {path}",
                file=output_stream,
            )
        else:
            print(
                f"Warning: {provider.value} lifecycle LEDs will not work until "
                "the shared hook is configured.",
                file=output_stream,
            )


def _agent_session_manager(
    config_directory: Path | None,
    sessions: AgentSessionLifecycle | None,
) -> tuple[AgentSessionManager, Path]:
    resolved = resolve_configuration_directory(config_directory)
    packaged = resolved.resolve() == packaged_configuration_directory().resolve()
    return (
        AgentSessionManager(
            configuration_loader=YamlConfigurationLoader(resolved),
            configuration_store=YamlAgentConfigurationStore(resolved),
            sessions=sessions or TmuxSessionAdapter(),
            allow_auto_start=not packaged,
        ),
        resolved,
    )


def run_agent_start(
    slot: int,
    *,
    config_directory: Path | None = None,
    sessions: AgentSessionLifecycle | None = None,
    output_stream: TextIO = sys.stdout,
) -> None:
    manager, resolved = _agent_session_manager(config_directory, sessions)
    if resolved.resolve() == packaged_configuration_directory().resolve():
        raise ValueError(
            "initialize user configuration with: agent-console config init"
        )
    agent = manager.start(slot)
    print(f"Started Agent {slot} in tmux {agent.tmux_session}.", file=output_stream)


def run_agent_focus(
    slot: int,
    *,
    config_directory: Path | None = None,
    sessions: AgentSessionLifecycle | None = None,
) -> None:
    manager, _resolved = _agent_session_manager(config_directory, sessions)
    manager.focus(slot)


def run_agent_show(
    slot: int,
    *,
    config_directory: Path | None = None,
    sessions: AgentSessionLifecycle | None = None,
) -> None:
    manager, _resolved = _agent_session_manager(config_directory, sessions)
    manager.show(slot)


def run_agent_stop(
    slot: int,
    *,
    config_directory: Path | None = None,
    sessions: AgentSessionLifecycle | None = None,
    output_stream: TextIO = sys.stdout,
) -> None:
    manager, resolved = _agent_session_manager(config_directory, sessions)
    if resolved.resolve() == packaged_configuration_directory().resolve():
        raise ValueError(
            "initialize user configuration with: agent-console config init"
        )
    agent = manager.stop(slot)
    print(f"Stopped Agent {slot} (tmux {agent.tmux_session}).", file=output_stream)


def run_agent_remove(
    slot: int,
    *,
    config_directory: Path | None = None,
    sessions: AgentSessionLifecycle | None = None,
    output_stream: TextIO = sys.stdout,
    hook_port: int = 8765,
    bridge_control: BridgeControlClient | None = None,
) -> None:
    manager, resolved = _agent_session_manager(config_directory, sessions)
    if resolved.resolve() == packaged_configuration_directory().resolve():
        raise ValueError(
            "initialize user configuration with: agent-console config init"
        )
    agent = manager.remove(slot)
    print(f"Removed Agent {slot} (tmux {agent.tmux_session}).", file=output_stream)
    if not (bridge_control or BridgeControlClient(hook_port)).reload_configuration(
        resolved
    ):
        print(
            "Warning: Bridge is unavailable; restart the service to refresh "
            "physical controls.",
            file=output_stream,
        )


def run_agent_list(
    *,
    config_directory: Path | None = None,
    sessions: AgentSessionLifecycle | None = None,
    output_stream: TextIO = sys.stdout,
) -> None:
    manager, _resolved = _agent_session_manager(config_directory, sessions)
    print("SLOT PROVIDER STATUS SESSION DIRECTORY", file=output_stream)
    for status in manager.list():
        agent = status.agent
        provider = agent.provider.value if agent.provider else "-"
        state = (
            "running" if status.running else "stopped" if agent.provider else "empty"
        )
        session = agent.tmux_session or "-"
        directory = agent.worktree_path or agent.project_path or "-"
        print(
            f"{agent.number} {provider} {state} {session} {directory}",
            file=output_stream,
        )


def run_codex_hook(
    slot: int | None,
    port: int,
    *,
    input_stream: TextIO = sys.stdin,
    error_stream: TextIO = sys.stderr,
    output_stream: TextIO = sys.stdout,
    environment: Mapping[str, str] = os.environ,
) -> None:
    del output_stream
    try:
        if slot is None:
            raw_slot = environment.get("AGENT_DECK_SLOT")
            try:
                slot = int(raw_slot) if raw_slot is not None else None
            except ValueError as error:
                raise ValueError("AGENT_DECK_SLOT must be an integer") from error
            if slot is None:
                raise ValueError(
                    "Codex hook requires --slot or AGENT_DECK_SLOT from "
                    "agent-console agent start"
                )
        payload = json.load(input_stream)
        if not isinstance(payload, dict):
            raise ValueError("Codex hook input must be a JSON object")
        CodexHookRelay(slot=slot, port=port, timeout=2).send(payload)
    except (ValueError, json.JSONDecodeError) as error:
        print(f"agent-console Codex hook warning: {error}", file=error_stream)


def run_claude_hook(
    slot: int | None,
    port: int,
    *,
    input_stream: TextIO = sys.stdin,
    error_stream: TextIO = sys.stderr,
    output_stream: TextIO = sys.stdout,
    environment: Mapping[str, str] = os.environ,
) -> None:
    del output_stream
    try:
        if slot is None:
            raw_slot = environment.get("AGENT_DECK_SLOT")
            try:
                slot = int(raw_slot) if raw_slot is not None else None
            except ValueError as error:
                raise ValueError("AGENT_DECK_SLOT must be an integer") from error
            if slot is None:
                raise ValueError(
                    "Claude hook requires --slot or AGENT_DECK_SLOT from "
                    "agent-console agent start"
                )
        payload = json.load(input_stream)
        if not isinstance(payload, dict):
            raise ValueError("Claude hook input must be a JSON object")
        ClaudeHookRelay(slot=slot, port=port, timeout=2).send(payload)
    except (ValueError, json.JSONDecodeError) as error:
        print(f"agent-console Claude hook warning: {error}", file=error_stream)


def run_device_info(
    identity: DeviceIdentity,
    *,
    output_stream: TextIO = sys.stdout,
) -> None:
    with RawHidTransport.connect(identity) as transport:
        info = transport.get_info()
    print(
        f"Protocol 1.{info.protocol_minor}; firmware "
        f"{'.'.join(str(part) for part in info.firmware_version)}; "
        f"slots {info.slot_count}; capabilities 0x{int(info.capabilities):04x}",
        file=output_stream,
    )


def run_device_snapshot(
    identity: DeviceIdentity,
    *,
    selected_slot: int | None,
    states: tuple[AgentState, AgentState, AgentState, AgentState, AgentState],
    output_stream: TextIO = sys.stdout,
) -> None:
    with RawHidTransport.connect(identity) as transport:
        transport.get_info()
        transport.set_state_snapshot(StateSnapshot(selected_slot, states))
    print("State snapshot applied.", file=output_stream)


if __name__ == "__main__":
    raise SystemExit(main())
