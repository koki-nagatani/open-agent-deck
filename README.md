# Open Agent Deck

[English](README.md) | [日本語](README.ja.md)

[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![macOS](https://img.shields.io/badge/macOS-Apple%20silicon-black.svg)](#requirements)

Control several AI coding agents from one physical deck.

Open Agent Deck shows the state of Codex and Claude Code sessions on RGB keys.
Select an Agent, jump to its terminal, inspect its diff, change its model, and
respond to a visible permission prompt without searching through terminal
windows.

```text
Codex / Claude Code  ──hooks──▶  agent-console  ──Raw HID──▶  Handyman v2
        ▲                              │                            │
        └──────────── tmux actions ────┴──── physical controls ─────┘
```

> [!IMPORTANT]
> Version 0.1 is an early macOS release for technical users. The standalone
> binary is unsigned and not notarized. Review the limitations below before
> installing it.

## What it does

- Monitors five Codex or Claude Code sessions independently.
- Shows `idle`, `running`, `needs approval`, `completed`, and `error` with RGB.
- Focuses the selected Agent's tmux session and brings Terminal or WezTerm
  forward.
- Opens the Agent's Git diff in a tmux popup.
- Opens provider-native model and reasoning selectors.
- Confirms or rejects the provider's **visible** permission UI.
- Plays a macOS sound when an Agent completes.
- Keeps Agent processes running after the Deck terminal is closed.

Open Agent Deck does not silently approve commands. Permission buttons send
input only to the selected, visible Agent pane while a permission or navigation
state is active.

## Requirements

The first release supports this tested setup:

- Apple silicon Mac
- [tmux](https://github.com/tmux/tmux)
- [Codex CLI](https://github.com/openai/codex),
  [Claude Code](https://github.com/anthropics/claude-code), or both
- macOS Terminal or [WezTerm](https://wezterm.org/)
- Handyman v2 with the matching Open Agent Deck firmware for physical RGB and
  Raw HID controls

The Host can run without Handyman hardware, but physical controls and RGB
require the separately released GPL firmware.

## Install

### 1. Prepare the Handyman

Download and flash the matching UF2 from the
[firmware release](https://github.com/koki-nagatani/open-agent-deck-firmware/releases/latest).
Follow the firmware repository's
[flashing guide](https://github.com/koki-nagatani/open-agent-deck-firmware/blob/main/docs/FLASHING.md)
and back up your Remap keymap first.

Skip this step if you want to evaluate the Host without physical RGB.

### 2. Install the macOS Host

Download `open-agent-deck-0.1.0-macos-arm64.zip` and its `.sha256` file from the
[latest Host release](https://github.com/koki-nagatani/open-agent-deck/releases/latest),
then verify and install it:

```bash
shasum -a 256 -c open-agent-deck-0.1.0-macos-arm64.zip.sha256
unzip open-agent-deck-0.1.0-macos-arm64.zip
cd open-agent-deck-0.1.0-macos-arm64
./install.sh
```

If an existing source installation already owns `agent-console`, preserve and
replace it with:

```bash
./install.sh --force-link
```

The installer places the runtime under
`~/Library/Application Support/Open Agent Deck/bin` and creates
`~/.local/bin/agent-console`. If the command is not found in a new terminal,
add `~/.local/bin` to `PATH`.

Because v0.1 is unsigned, macOS may block its first launch. Allow the downloaded
binary through **System Settings → Privacy & Security**, then retry. The setup
wizard separately explains how to add the exact installed executable to
**Accessibility** for global key handling.

### 3. Run guided setup

```bash
agent-console setup
agent-console service start
agent-console doctor
```

Setup asks for:

- Terminal or WezTerm
- the default provider for new Agents
- a connected compatible Deck device, or no device
- macOS Accessibility registration

It installs the per-user background service but deliberately leaves it stopped
until `service start`, allowing Accessibility to be recorded safely first.
`doctor` then checks the installation, dependencies, service, device, and hook
routing without changing them.

### 4. Create your first Agent

Run this inside the project you want the Agent to use:

```bash
cd ~/work/my-project
agent-console agent create 1
```

The command uses the provider selected during setup, creates `agent-1` in tmux,
and offers to install the provider's shared lifecycle hook. Restart the provider
and trust the Deck command in its `/hooks` screen when requested.

Then open the Deck terminal:

```bash
agent-console open
```

Select Agent 1 on the Handyman and press Focus.

Opening the Deck terminal is optional. If no tmux client is attached, pressing
Focus starts a configured stopped Agent when necessary, opens the Terminal or
WezTerm selected during setup, and attaches it directly to that Agent. Use
`agent-console open` when you want the one-shot Agent status list and a reusable
Deck shell before choosing an Agent.

## Everyday use

Handyman v2 button placement, encoder directions, approval controls, and the
complete physical workflow belong to the firmware and are documented in its
[keymap and usage guide](https://github.com/koki-nagatani/open-agent-deck-firmware/blob/main/docs/KEYMAP.md).

### Manage Agents

```bash
agent-console agent list
agent-console agent create 2
agent-console agent start 2
agent-console agent focus 2
agent-console agent stop 2
agent-console agent remove 2
```

- `stop` ends only the tmux session. Its project and slot assignment remain.
- `remove` clears a stopped slot. It never deletes the project or Git worktree.
- Closing the Deck terminal does not stop Agent sessions.

### Service and diagnostics

```bash
agent-console service status
agent-console service logs
agent-console service restart
agent-console doctor
```

Stop the service before opening Remap/VIA or removing Accessibility permission:

```bash
agent-console service stop
```

The Bridge and Remap may compete for the same Raw HID interface. Close Remap
before restarting the service.

## Known limitations

- macOS on Apple silicon is the only prebuilt target for v0.1.
- The standalone binary is unsigned and not notarized.
- Accessibility must be granted manually to the installed `agent-console`.
- Codex and Claude Code keep ownership of their native permission and selection
  interfaces; UI changes in providers can affect automated key sequences.
- Provider hook trust and duplicate hook sources must be reviewed in each
  provider's `/hooks` screen.
- Handyman firmware is distributed separately under GPL-3.0-or-later.

## Documentation

### For users

- [Host CLI and configuration reference](docs/HOST_REFERENCE.md)
- [Provider hooks and interaction limits](docs/PROVIDER_HOOKS.md)
- [Firmware flashing guide](https://github.com/koki-nagatani/open-agent-deck-firmware/blob/main/docs/FLASHING.md)
- [Firmware keymap](https://github.com/koki-nagatani/open-agent-deck-firmware/blob/main/docs/KEYMAP.md)
- [Raw HID protocol](docs/protocol/raw-hid-v1.md)

### For contributors and maintainers

Developer installation is intentionally separate from the product flow:

```bash
git clone https://github.com/koki-nagatani/open-agent-deck.git
cd open-agent-deck
uv sync --extra device --extra macos
uv run ruff check .
uv run python -m unittest discover -s tests
```

- [Architecture and design](docs/AGENT_DECK_DESIGN.md)
- [Dependency and license policy](docs/DEPENDENCY_LICENSE_POLICY.md)
- [Release process](docs/RELEASING.md)
- [Firmware source](https://github.com/koki-nagatani/open-agent-deck-firmware)

## Project status

Open Agent Deck is usable today but remains an early project. Bug reports and
hardware validation reports are welcome in GitHub Issues. Additional device and
host adapters are planned after the first release is stabilized.

## License

The Host is licensed under [Apache-2.0](LICENSE). The separate QMK-derived
Handyman firmware is licensed under GPL-3.0-or-later. See
[NOTICE](NOTICE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
