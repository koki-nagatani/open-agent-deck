# Host CLI and configuration reference

This is the detailed reference for Open Agent Deck operators. Start with the
[product README](../README.md) for installation and the shortest working flow.

[English](../README.md) | [日本語](../README.ja.md)

[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](../LICENSE)

Open Agent Deck is an open, provider-independent physical control plane for AI
coding agents. It lets you monitor and operate multiple Codex and Claude Code
sessions from a programmable keyboard or macro pad without keeping every
terminal in view.

## Why Open Agent Deck?

Coding agents increasingly work in parallel and continue running while you move
to another task. Open Agent Deck turns their lifecycle into a small set of
shared states and actions, independent of the agent provider:

```text
Codex / Claude Code
        ↓ hooks
Open Agent Deck
        ↓ shared state and actions
Keyboard input + live RGB device output
```

Select an Agent, jump to its tmux session, inspect its diff, open its terminal,
and hear when work completes. Provider-specific events stay behind adapters, so
additional agents, session managers, and physical devices can be added without
changing the core model.

## Available now

- Codex and Claude Code lifecycle monitoring through their official hooks
- Five configurable Agent slots with shared lifecycle states
- Global macOS keyboard input from programmable keyboards and macro pads
- tmux Focus, Diff, and Terminal actions
- Configurable macOS completion sounds
- Public YAML defaults with machine-specific overrides
- A standalone `agent-console` command installed with uv
- A draft, provider-neutral [Raw HID protocol](protocol/raw-hid-v1.md)
- Raw HID protocol codec, transport, and device diagnostic commands
- Persistent five-slot RGB output with disconnect/reconnect recovery
- Host-configured semantic Agent/UI controls with RGB feedback and safe
  Keyboard HID/no-op fallback
- Separately distributed Handyman v2 QMK development firmware

## Planned

- Additional device and host adapters

Shift-modified host actions still use macOS global keyboard events. Configured
Agent selection and UI controls use semantic Raw HID input while the Host
lease is live; lifecycle state, control profiles, and feedback travel to the
device over the same provider-neutral protocol.

## Host and firmware projects

This repository contains the provider-independent Python host bridge and will
remain licensed under Apache-2.0. The Handyman v2 development firmware lives in
the separate `open-agent-deck-firmware` repository under GPL-3.0-or-later,
because it is derived from QMK and the Handyman firmware.

The projects will communicate through the documented
[Raw HID protocol](protocol/raw-hid-v1.md). The host package will not
bundle GPL firmware or QMK source, allowing other keyboards, macro pads, and
device implementations to use the host independently. Firmware source, build
instructions, and matching UF2 releases will be published together in the
firmware repository.

### Raw HID device diagnostics

Install the optional device dependency before testing development firmware:

```bash
uv sync --extra device
```

The Handyman v2 development firmware uses USB vendor ID `0x8884` and product
ID `0x0908`, which are the diagnostic command defaults. Read its protocol
information, then send one five-slot state snapshot:

```bash
uv run agent-console device info
uv run agent-console device snapshot --selected 3 \
  off idle running needs_approval completed
```

The snapshot command performs the protocol handshake first and reports success
only after the firmware acknowledges the complete state. Use `--vendor-id`,
`--product-id`, `--usage-page`, `--usage-id`, and `--serial` for a different
firmware identity or when multiple matching devices are attached.

### Persistent RGB output

Raw HID output is disabled by default, so the bridge remains usable without a
physical device or the optional dependency. Enable it in `agents.yaml`:

```yaml
device:
  raw_hid:
    enabled: true
    vendor_id: 0x8884
    product_id: 0x0908
    usage_page: 0xFF60
    usage_id: 0x0061
    serial_number: null
```

Then start the bridge with the device dependency available:

```bash
uv sync --extra device --extra macos
uv run agent-console start --input keyboard --hook-port 8765
```

Selection and provider lifecycle changes send a complete five-slot snapshot in
the background. Device discovery and I/O failures do not reject Agent updates.
After a disconnect, the adapter retries with exponential backoff from one
second to 30 seconds and sends the newest complete snapshot after reconnecting.
Transient action feedback is never replayed after reconnecting.
The `controls` section in `keymap.yaml` binds each Agent-only QMK key to one
semantic action and LED configuration. With protocol 1.2 firmware these inputs
travel over Raw HID; `--input keyboard` concurrently keeps Shift-modified host
actions available. A short renewable lease restores each control's configured
`keyboard` or `no_op` behavior if the bridge disconnects.
Existing custom configurations without `device.raw_hid` retain console LED
diagnostics and do not attempt device discovery.
Remap/VIA and the Bridge may not be able to open the same Raw HID interface at
the same time. Stop the Bridge before opening Remap, then close Remap before
restarting the Bridge. Keyboard fallback input while the Bridge is stopped is
normal and does not indicate damaged firmware.
On a normal Bridge shutdown, the host requests standby before closing Raw HID.
Agent 1–5 and F18–F20 return to the same QMK RGB effect/layer color as the other keys
without retaining stale Agent or approval state. Firmware also starts in this
standby presentation before the first Bridge connection. Older firmware falls
back to an all-off snapshot.

## Install as a tool

Install the current checkout into an isolated uv-managed environment:

```bash
uv tool install .
agent-console setup
```

`setup` initializes editable user configuration, asks whether `open` should use
macOS Terminal or WezTerm, records a default Codex or Claude Code provider for
new Agents, discovers compatible Open Agent Deck Raw HID devices
and lets the user select one, then shows a confirmation summary and
installs/replaces the per-user launchd service. Long-running discovery, service,
and diagnostic steps show a spinner in an interactive terminal. If
Accessibility is missing, setup can open the matching System Settings pane and
shows the exact standalone executable to allow. Before permission changes, it
stops the Bridge and waits for the Handyman control lease to expire. Because macOS does not add a command-line
executable automatically, setup prints the exact `+` → `Command+Shift+G` → paste
path procedure at the permission prompt. Setup leaves the service stopped and
prints `agent-console service start` as the next step. That fresh command checks
permission in the service process, which exits before Raw HID activation if
Accessibility is unavailable. Never revoke Accessibility from a running Bridge;
stop the service first. If Doctor reports a failure, setup keeps the
remediation instructions on screen and lets the user rerun the checks after
making the change (or explicitly skip for now). It then finishes with concrete
`open`, `agent create`, and provider-hook trust instructions. Setup does not
create Agents or modify provider hooks; the selected default is used only when
`agent create` omits `--provider`.

For unattended setup, make the terminal choice explicit:

```bash
agent-console setup --terminal terminal --default-provider codex \
  --raw-hid enabled --hook-port 8765
```

Existing `agents.yaml` and `keymap.yaml` files are retained. Machine-local
terminal and Raw HID choices are stored in `setup.yaml`, which overrides those
two values without rewriting the public/custom configuration sources.
Symlink-managed configuration files are rejected rather than replacing the
links; use `config init` in a regular directory or edit those targets manually.
Use `agent-console config init` directly when only configuration files are
needed and no background service should be installed.

### Required provider hook setup

Installing the tool and firmware alone does **not** configure Codex or Claude
Code. `agent create` offers to install the selected provider's shared hook.
Without provider hooks, tmux/key operations still work, but Deck cannot receive
lifecycle or attention state updates.

Complete the provider setup:

1. Start the listener with `agent-console start --input keyboard --hook-port 8765`.
2. For Codex, replace every legacy Deck `--slot N` relay with the documented
   dynamic command in `~/.codex/hooks.json`. Deck-launched providers inherit
   `AGENT_DECK_SLOT`, so the same hook routes each Codex process to its own slot.
   The hook reports attention and returns immediately without deciding.
3. Restart Codex and open `/hooks`. Review every user, project, TOML, and plugin
   source; remove or disable duplicate legacy Deck relays, then trust the one
   intended dynamic command.
4. For Claude Code, replace fixed-slot Deck HTTP hooks with the documented
   dynamic command hooks. Open `/hooks`, review user, project, local, managed,
   and plugin sources, and remove or disable every duplicate legacy Deck relay.
5. Restart the provider and verify that a prompt changes the corresponding LED
   to `RUNNING`, then verify that a permission request shows the provider's
   complete native UI.

See [Claude Code state hooks](#claude-code-state-hooks) and
[Codex state hooks](#codex-state-hooks) for complete JSON that preserves
unrelated user settings. Hook setup is machine-local and is not written by
`setup` or `config init`.

### Diagnose local setup

Run the read-only doctor after installation or whenever input, LEDs, sessions,
or provider state updates do not work:

```bash
agent-console doctor
```

It checks macOS and the active executable, YAML configuration, Accessibility,
tmux, configured Codex/Claude executables, the selected terminal application,
launchd status, the configured Raw HID interface, and provider hook routing
references in each JSON file. `PASS` means the local prerequisite was
observed, `WARN` identifies an optional or inactive feature, and `FAIL` exits
with status 1 and prints a suggested next action. Doctor never rewrites provider
settings, configuration, launchd, permissions, or device state. Hook inspection
confirms only that a matching slot reference exists; provider trust and a live
event still require the manual validation described above.

### Create an Agent session

Assign an empty slot to an existing project directory and launch its configured
provider in a detached tmux session. Setup records the default provider. When
`--provider` and `--project` are omitted, `create` uses that preference and
stores the current working directory as an absolute path:

```bash
cd ~/work/my-project
agent-console agent create 2
```

Both values can still be specified explicitly:

```bash
agent-console agent create 2 \
  --provider claude \
  --project ~/work/my-project
```

The default session is `agent-<slot>` and its first window is named `agent`.
On the first Agent for a provider, `create` detects a missing shared dynamic
hook and asks before installing it. The existing JSON file is backed up as
`*.before-open-agent-deck`; unrelated settings and hooks are preserved. Later
Agents reuse that provider hook without another prompt. Use
`--hook-setup install` for non-interactive installation or `--hook-setup skip`
to create the Agent without lifecycle LEDs. `agent start` never edits hooks.
After a successful create, the CLI asks the running local Bridge to reload the
updated slots; no service restart is normally required. If the Bridge is down,
creation still succeeds and prints an explicit restart warning.
Use `--worktree <path>` to launch in an existing worktree or `--session <name>`
for an explicit tmux session name. The command rejects occupied slots, missing
directories, missing provider executables, and existing tmux sessions. It does
not create/delete a project or worktree and does not replace an existing Agent.
Creation verifies that the provider-backed session survives the immediate tmux
startup check. Later provider exits are handled by its normal lifecycle rather
than treated as a creation transaction failure.

To create a new branch and worktree as part of assignment, use both options:

```bash
agent-console agent create 4 \
  --provider codex \
  --project ~/work/my-project \
  --new-worktree ~/worktrees/my-project-agent-4 \
  --branch agent/slot-4
```

`--worktree` and `--new-worktree` are mutually exclusive. A new worktree always
uses a new branch; existing paths and existing branches are rejected by Git.
The host never removes a worktree automatically. If provider/session startup or
configuration saving fails after Git creates it, the error leaves the worktree
intact and it can be reused with `--worktree` after the cause is corrected.

`agents.yaml` remains the source of truth. The command serializes concurrent
configuration edits, creates the tmux session before saving the assignment,
and removes only that newly created session if the save fails. Initialize an
editable configuration with `agent-console config init` before using this
command.

Inspect and operate configured sessions without editing their assignment:

```bash
agent-console agent list
agent-console agent start 2
agent-console agent focus 2
agent-console agent show 2
agent-console agent stop 2
agent-console agent remove 2
```

`list` reports all five Slots as `empty`, `stopped`, or `running`. `start`
launches a configured stopped Agent without changing the current terminal and
rejects an already running Agent. `focus` starts a configured stopped Agent when
necessary and then attaches or switches to it; an empty Slot is rejected.
`show` switches an existing session to its `agent` window and does not start a
missing session. `stop` terminates only the Agent's tmux session and preserves
its slot assignment, project, worktree, branch, and files, so `start` can launch
it again. `remove` clears a stopped Agent's YAML assignment; it rejects a
running Agent until `stop` is used and never deletes project or worktree data.
Successful removal also reloads the running Bridge so the physical Slot becomes
empty immediately.

Automatic start requires an initialized user configuration and an absolute
`project_path` or `worktree_path`. This makes launch behavior independent of the
directory where the bridge command runs. Relative paths in older manually
edited configurations may still focus an already running session, but must be
changed to absolute paths before `start` or automatic start can launch it.
Bundled defaults remain read-only: they may focus an existing session but never
create a lock file or automatically start one.

Agent-only Raw HID events have deterministic priority over Quartz keyboard
actions collected in the same run-loop cycle. This guarantees that a rapid
Agent Select followed by Focus targets the newly selected Agent. Diagnostic
`--show-keycodes` mode does not activate semantic profiles or route semantic
actions; after any preceding lease expires (at most three seconds with the
default profile), controls fall back to Keyboard HID and are shown as keycodes.

To explicitly attach the current terminal to a configured tmux session:

```bash
agent-console tmux attach agent-3
```

This low-level diagnostic command operates on the explicitly named session; it
does not use the selected Agent or YAML registry. When invoked inside tmux it
switches the current client. Outside tmux it attaches the current terminal. The
command requires `tmux` to be installed.

Run the persistent bridge with one key name per input line:

```bash
agent-console start
```

Enter `F15` and `Shift+F14` on separate lines. Press Ctrl-D to stop. This development
adapter prints LED and Focus actions without invoking tmux; it proves the bridge
lifecycle without blocking its input loop.

The default host-action keys are `Shift+F13` for Diff, `Shift+F14` for Focus,
`Shift+F15` for Agent, `Shift+F16` for Terminal, `Ctrl+F17` for the provider's
model selector, and `Ctrl+F18` for its reasoning-effort selector. Focus selects the Agent's
tmux session without changing its current window, then brings the configured
Terminal or WezTerm application to the foreground. If no tmux client is
attached, Focus opens the configured terminal and attaches it directly to the
selected Agent's Agent window, so running `agent-console open` first is not
required. Agent returns to the
lowest-numbered window where the Agent was started. Diff opens `git diff` in a
tmux popup for the Agent's worktree or project. Terminal creates or selects a
fixed `terminal` window in that session, starting in
`worktree_path` when set or `project_path` otherwise. Repeated Terminal presses
reuse the same window.

The model and reasoning actions open the selected provider's native TUI rather
than changing hidden configuration. The wheel or arrow keys move through the
choices, F20 confirms, and F19 returns. Codex uses its `/model` flow (advancing
directly to the current model's effort list for the reasoning action); Claude
Code uses `/model` and `/effort`. The action succeeds only while the selected
Agent pane is visible, and it automatically enables navigation mode.
It also brings the configured Terminal or WezTerm application to the foreground
so ordinary wheel, arrow, and Escape keyboard events reach the visible picker.

Permission hooks are attention-only: they never approve an unseen command and
return immediately so the provider can render its complete native choices.
When the selected Agent is `NEEDS_APPROVAL`, F20 accepts through the provider's
visible UI (`y` for Codex and Enter for Claude Code), while F19 sends Escape to
reject or cancel. For multi-choice screens, press F18 to enter explicit
navigation mode: wheel/arrow keys move the highlight, F20 sends Enter, and F19
sends Escape. Press F18 again to leave the mode. Outside permission attention
or navigation mode, F19/F20 never send terminal input. The mappings use
`decision.confirm`, `decision.back`, and `decision.mode.toggle` and may be
customized in `keymap.yaml`. F20 is green and F19 red during permission
attention; navigation mode additionally lights F18 amber.

On macOS, install the optional Quartz adapter and monitor global function keys:

```bash
uv tool install --force '.[macos]'
agent-console start --input keyboard
```

macOS requires Accessibility permission for the application that launches the
tool. F13 through F20 use the standard macOS virtual keycodes. Shift, Control,
Option, and Command combinations are normalized, for example `Shift+F14`.
Recognized console keys are consumed so they do not trigger shortcuts in the
foreground application; other keys continue to the application normally.

### macOS Accessibility permission

Installation does not request this permission. The permission is required when
`agent-console start --input keyboard` first attempts to monitor and consume
global keys. Open **System Settings → Privacy & Security → Accessibility** and
enable the application that launches the command:

- Terminal when running from Terminal
- iTerm2 when running from iTerm2
- Visual Studio Code when running from its integrated terminal or Codex

Restart the launching application after granting permission if keyboard mode
still reports that macOS keyboard control is unavailable. The permission cannot
be granted automatically by the tool. A future standalone app will request
permission under its own application identity instead of the terminal host.

To diagnose a keyboard-specific key, run
`agent-console start --input keyboard --show-keycodes`; every press is reported
as `[modifiers+]KEYCODE_<number>`—for example, `Shift+KEYCODE_113`—and remains
available to the foreground application. The `macos_keycodes` mapping uses only
the integer portion. Add the discovered code and corresponding semantic key to
`keymap.yaml`, replacing the placeholder below:

```yaml
keys:
  DeviceFocus: agent.focus

macos_keycodes:
  YOUR_DISCOVERED_KEYCODE: DeviceFocus
```

Only key names present under `keys` are consumed in normal keyboard mode. Press
Ctrl-C to stop. Hardware HID input is not implemented yet.

To make Focus switch the current tmux client instead of printing a diagnostic,
run the persistent bridge from inside tmux:

```bash
agent-console start --input keyboard --session-output tmux
```

The bridge uses `tmux switch-client`, so it keeps monitoring keys after the
client moves to another session. When started outside tmux, it targets the most
recently active attached tmux client. A Focus, Diff, Agent, or Terminal action
is rejected when no client is attached, while hooks, device output, and other
monitoring continue. Use the explicit `agent-console tmux attach <session>`
command when attachment is intended.

### Run the bridge at login with launchd

Initialize editable configuration and install the per-user macOS service once:

```bash
agent-console config init
agent-console service install
```

The service starts at login and restarts after an unexpected exit. It runs the
keyboard bridge, tmux host actions, Raw HID output, and provider hooks on port
8765 without a `bridge-test` tmux session or an open terminal. Stop any manually
started bridge before installation so only one process owns the hook port and
Raw HID interface.

Open a macOS Terminal window attached to the reusable `deck` display session:

```bash
agent-console open
```

This creates the `deck` tmux session when absent and otherwise attaches another
client to it. Each open refreshes the reserved `status` window, runs
`agent-console agent list` once, and leaves a login shell after the snapshot.
An existing `status` window is respawned in place, so attached clients retain the
same window identity. It does not create, replace, or stop any configured `agent-N`
session. The display session and managed status shell always start in the
current user's home directory, so reopening does not inherit a deleted or
unreadable caller directory. After the terminal launches, `open` exits without waiting for its GUI
window to close and asks the local Bridge to clear the selected Agent display;
provider lifecycle states are retained. If the Bridge is stopped, opening the
terminal still succeeds. After it is attached, select an Agent and press Focus. Use
`agent-console open --session <name>` only when a different display-session
name is desired. macOS Terminal is the product default. Set
`terminal.application: wezterm` in `agents.yaml`, or pass
`agent-console open --terminal wezterm`, to use WezTerm. The interactive setup
flow writes this preference.

The background Bridge monitors attached tmux clients. When the last visible
client closes or detaches, it clears only the selected-Agent/navigation display.
Configured Agent tmux sessions, provider processes, and lifecycle state colors
continue in the background until explicitly stopped.

Manage it without entering tmux:

```bash
agent-console service status
agent-console service restart
agent-console service stop
agent-console service start
agent-console service logs
agent-console service uninstall
```

`service stop` keeps the LaunchAgent definition for a later `service start`;
`service uninstall` removes that definition but leaves configuration and logs.
The generated plist is stored at
`~/Library/LaunchAgents/com.openagentdeck.bridge.plist`, and logs are under
`~/Library/Logs/Open Agent Deck/`. Re-run `service install --force` after the
installed `agent-console` path, configuration directory, PATH, or hook port
changes.

The launchd process does not inherit Terminal's Accessibility authorization.
On the first background start, inspect `agent-console service logs` and grant
Accessibility access to the executable macOS reports for the background
process if global keyboard monitoring is rejected. With the source installation
described above, that executable is the Python interpreter used by the installed
tool; the permission is not restricted to only the `agent-console` script.

### Distribution formats

Open Agent Deck will initially provide the same launchd-backed service in two
forms:

1. **Source installation for OSS developers.** Install with `uv tool`; Python
   3.13 is required, and background keyboard monitoring requires Accessibility
   access for that installation's Python executable.
2. **Unsigned standalone binary.** Python is bundled and is not required on the
   user's Mac. Accessibility access applies to the dedicated `agent-console`
   binary, but macOS may require a manual Gatekeeper override on first use.

A signed and notarized `.app` with a menu-bar UI is planned later. It will
provide the smoothest permission and startup experience, but it is not required
to remove the end-user Python dependency. The standalone build will first be
validated as an unpacked distribution before producing a one-file artifact, so
missing native or package resources are visible during development.

Maintainers can build the first macOS standalone prototype on the target
architecture and install it at a stable per-user path with:

```bash
./scripts/build-macos-binary.sh
./dist/macos/agent-console/agent-console --help
./scripts/package-macos-release.sh
./scripts/install-macos-binary.sh --force-link
agent-console --help
```

The script uses a pinned PSF-derived permissively licensed cx_Freeze build tool
in an ephemeral `uv` environment; cx_Freeze is not an application runtime
dependency. The output directory is an unsigned development artifact, not yet
a public release. Its native extension architecture matches the build
environment; the current prototype must not be advertised as a cross-built or
universal release merely because its launcher contains multiple architectures.
`package-macos-release.sh` derives the advertised architecture from the bundled
native HID extension, creates a versioned ZIP under `dist/releases`, verifies
the required license inventory, and writes its SHA-256 checksum. See the
[release process](RELEASING.md) before publishing either Host or firmware
artifacts.
The installer copies the complete runtime to
`~/Library/Application Support/Open Agent Deck/bin` and creates
`~/.local/bin/agent-console`; it never adds `dist` to `PATH`. `--force-link` is
required when that CLI path belongs to a source installation, and preserves the
old entry as `~/.local/bin/agent-console.before-standalone`. Configuration,
logs, Agent sessions, projects, and worktrees are not modified. After changing
distribution forms, re-run `agent-console service install --force` so launchd
stores the stable executable path.

Reinstall the tool after making local changes:

```bash
uv tool install --force --editable '.[device,macos]'
uv tool update-shell
```

Once releases are published to PyPI, the macOS installation will use
`uv tool install 'open-agent-deck[device,macos]'` instead.

## Architecture

The host bridge follows a lightweight hexagonal architecture. Domain and
application code do not depend on keyboard, HID, tmux, Codex, or Claude
implementations; those integrations stay behind replaceable adapters. See
[the design](AGENT_DECK_DESIGN.md) for the boundaries and roadmap.

## Development

Python 3.13.9 is selected through pyenv.

```bash
uv sync --locked
uv run ruff check .
uv run python -m unittest discover -s tests
uv run agent-console simulate F15 Shift+F14
```

The final command loads the public default configuration bundled with the tool,
selects Agent 3, and sends its tmux session to the focus output port.

For milestone changes, run an independent read-only review before committing:

```text
Use $review-agent-deck to review the current changes before commit.
```

The repository-scoped skill lives in `.agents/skills/review-agent-deck` and
is available to Codex sessions launched anywhere inside this repository.

## Configuration

The Python package contains the repository's public, working Handyman layout.
It is used when no user configuration or explicit override exists.

On macOS, use F13 through F20 or combinations such as `Shift+F14` in the key
map. F21 through F24 may be translated into ordinary navigation-key codes rather
than distinct function keys; for example, the tested F23 mapping arrived as the
same virtual keycode as Up Arrow. Mapping such a code would also capture the
ordinary navigation key while the bridge is running. Use `--show-keycodes` to
verify the actual events before adding a custom mapping.

Create an editable, machine-specific copy in macOS Application Support:

```bash
uv run agent-console config init
uv run agent-console config path
```

By default this creates:

```text
~/Library/Application Support/Open Agent Deck/
├── agents.yaml
└── keymap.yaml
```

The custom directory can also be selected for a shell session:

```bash
export AGENT_DECK_CONFIG_DIR="$HOME/.config/open-agent-deck"
uv run agent-console simulate F15 Shift+F14
```

Configuration is resolved in this order:

1. `--config-dir`
2. `AGENT_DECK_CONFIG_DIR`
3. Initialized `Open Agent Deck` user configuration
4. Defaults bundled with the installed tool

The `agent-console` CLI name remains unchanged. New `config init` calls write to
the `Open Agent Deck` directory.

If a user configuration was initialized before the host-action layout changed,
set `Shift+F13: view.diff`, `Shift+F14: agent.focus`,
`Shift+F15: agent.view`, `Shift+F16: agent.terminal`,
`Ctrl+F17: provider.model.select`, and
`Ctrl+F18: provider.reasoning.select` in its `keymap.yaml`,
plus `F20: decision.confirm` and `F19: decision.back`, replacing the older F23
or Shift+F15 through Shift+F17 bindings. Escape remains unmapped so it can pass
through to close tmux popups.
User configuration is a complete override and does not merge newly bundled
controls. Add this block under `controls:` as part of the migration:

```yaml
  decision_mode:
    key: F18
    action: decision.mode.toggle
    disconnected_behavior: no_op
    led:
      index: 19
      available_color: "#ffaa00"
      feedback_color: "#ffaa00"
      feedback_duration_ms: 300
```

Do not use `config init --force` for this migration because it would overwrite
the rest of the private key mappings.

See [the design](AGENT_DECK_DESIGN.md) and
[the dependency license policy](DEPENDENCY_LICENSE_POLICY.md). The
[provider hook reference](PROVIDER_HOOKS.md) compares the current Codex and
Claude Code hook surfaces and explains the boundary between semantic choices
and terminal scrolling.

## Claude Code state hooks

The bridge can receive official Claude Code command hooks and normalize them
into the shared Agent state model:

```bash
agent-console start --input keyboard --hook-port 8765
```

Deck-launched Claude processes inherit `AGENT_DECK_SLOT`. Replace fixed-slot
Deck HTTP hooks with entries like the following in Claude Code `settings.json`;
preserve unrelated settings and hooks. Claude merges hooks from multiple
sources, so use `/hooks` to ensure only the intended dynamic Deck relay remains:

```json
{
  "hooks": {
    "UserPromptSubmit": [{
      "hooks": [{
        "type": "command",
        "command": "agent-console claude hook --port 8765"
      }]
    }],
    "PreToolUse": [{
      "hooks": [{
        "type": "command",
        "command": "agent-console claude hook --port 8765"
      }]
    }],
    "PostToolUse": [{
      "hooks": [{
        "type": "command",
        "command": "agent-console claude hook --port 8765"
      }]
    }],
    "PostToolUseFailure": [{
      "hooks": [{
        "type": "command",
        "command": "agent-console claude hook --port 8765"
      }]
    }],
    "PermissionRequest": [{
      "hooks": [{
        "type": "command",
        "command": "agent-console claude hook --port 8765",
        "timeout": 3
      }]
    }],
    "Notification": [{
      "hooks": [{
        "type": "command",
        "command": "agent-console claude hook --port 8765"
      }]
    }],
    "Stop": [{
      "hooks": [{
        "type": "command",
        "command": "agent-console claude hook --port 8765"
      }]
    }],
    "StopFailure": [{
      "hooks": [{
        "type": "command",
        "command": "agent-console claude hook --port 8765"
      }]
    }],
    "SessionEnd": [{
      "hooks": [{
        "type": "command",
        "command": "agent-console claude hook --port 8765"
      }]
    }]
  }
}
```

The initial mapping is UserPromptSubmit, PreToolUse, PostToolUse, and
PostToolUseFailure → RUNNING; PermissionRequest → NEEDS_APPROVAL; Stop →
COMPLETED; StopFailure → ERROR; and SessionEnd → OFF. A permission state remains
visible while the provider shows its native decision UI. Deck returns no
decision from the hook; use navigation controls only after reading that UI. Supported Notification events
can also map to NEEDS_INPUT or NEEDS_APPROVAL. SessionStart does not support HTTP
hooks, so slots remain at their configured initial state until the first
supported event. Although SessionStart supports command hooks, the current Deck
configuration intentionally starts reporting at the first consumed event. The relay forwards only the event name and notification type
to the listener on `127.0.0.1`; prompt and tool contents stay out of Deck. It never creates
persistent allow rules: each physical decision applies only to the oldest
pending request for the selected Agent slot. See the
[Claude Code hooks reference](https://code.claude.com/docs/en/hooks).

## Codex state hooks

Codex lifecycle hooks are command hooks, so the installed tool relays their JSON
input to the same local provider listener used by Claude Code. The bundled
default assigns Agent 1 to Codex and Agent 3 to Claude Code:

```bash
agent-console start --input keyboard --hook-port 8765
```

Replace all legacy Deck `--slot N` entries in `~/.codex/hooks.json` with entries
like the following; preserve unrelated hooks and settings. Do not append these
while retaining an older Deck relay for the same event:

```json
{
  "description": "Report Deck-launched Codex state to Open Agent Deck.",
  "hooks": {
    "SessionStart": [{
      "hooks": [{
        "type": "command",
        "command": "agent-console codex hook --port 8765",
        "timeout": 3
      }]
    }],
    "UserPromptSubmit": [{
      "hooks": [{
        "type": "command",
        "command": "agent-console codex hook --port 8765",
        "timeout": 3
      }]
    }],
    "PreToolUse": [{
      "hooks": [{
        "type": "command",
        "command": "agent-console codex hook --port 8765",
        "timeout": 3
      }]
    }],
    "PermissionRequest": [{
      "hooks": [{
        "type": "command",
        "command": "agent-console codex hook --port 8765",
        "timeout": 3
      }]
    }],
    "PostToolUse": [{
      "hooks": [{
        "type": "command",
        "command": "agent-console codex hook --port 8765",
        "timeout": 3
      }]
    }],
    "Stop": [{
      "hooks": [{
        "type": "command",
        "command": "agent-console codex hook --port 8765",
        "timeout": 3
      }]
    }],
    "SessionEnd": [{
      "hooks": [{
        "type": "command",
        "command": "agent-console codex hook --port 8765",
        "timeout": 3
      }]
    }]
  }
}
```

Codex requires non-managed command hooks to be reviewed before they run. Open
`/hooks` in Codex, inspect every user, project, TOML, and plugin source, and
trust the intended command. Codex runs matching hooks from all applicable
sources, so remove or disable every legacy Deck `--slot N` relay; otherwise one
event can be delivered to multiple slots. For a
Deck-created or Deck-started Agent, the provider process inherits
`AGENT_DECK_SLOT`; the global hook reads it at event time. This keeps events
separated when only the intended dynamic Deck relay is enabled. A manually launched
Codex process without that environment variable leaves the relay advisory and
does not update a slot. The explicit `--slot N` form remains available for
diagnostics and compatibility but should not be duplicated globally.
For PermissionRequest, the relay reports attention and exits without a decision,
so Codex renders its complete native choices. It does not relay the prompt or
tool input to the bridge. An unavailable bridge remains advisory.

The initial mapping is SessionStart → IDLE; UserPromptSubmit, PreToolUse, and
PostToolUse → RUNNING; PermissionRequest → NEEDS_APPROVAL; Stop → COMPLETED;
and SessionEnd → OFF. See the
[official Codex hooks documentation](https://learn.chatgpt.com/codex/hooks).

## macOS completion sound

On macOS, the bridge plays the system Glass sound when an Agent transitions
from any other state to COMPLETED. Repeated COMPLETED events do not replay the
sound, but a later RUNNING → COMPLETED transition does. Playback uses the
macOS-provided `afplay` command asynchronously, so it does not delay provider
hook responses and adds no Python dependency.

The bundled default is equivalent to this section in `agents.yaml`:

```yaml
notifications:
  sound:
    enabled: true
    completed: /System/Library/Sounds/Glass.aiff
```

Existing custom configurations use this default when the section is absent.
Set `enabled: false` to disable completion sounds, or set `completed` to another
sound-file path. `~` is expanded for custom paths. Sound playback is advisory:
an unavailable player or sound file never rejects an Agent state update.

## License

The provider-independent Python host, bundled configuration, and protocol work
in this repository are licensed under the [Apache License 2.0](../LICENSE).

The QMK-derived development firmware is maintained separately in the
`open-agent-deck-firmware` repository under GPL-3.0-or-later with its upstream
copyright and license notices. Release artifacts will be published from that
repository and will not be bundled in this Python package.
