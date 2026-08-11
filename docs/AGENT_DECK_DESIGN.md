# Open Agent Deck Design

## 1. Overview

This project turns a **Handyman v2** macro pad into a physical console for operating and monitoring multiple AI coding agents.

The device is intended to control up to **5 concurrent agent sessions** running on a Mac, where each slot can be backed by either **Codex** or **Claude Code**.

The core experience is:

- Select Agent 1–5 from physical keys
- See agent state through per-key RGB LEDs
- Focus the selected agent
- Inspect diff / terminal
- Navigate visible provider choices, stop, retry
- Move between agents and tasks using rotary encoders / scroll wheel
- Continue using Chrome, Word, etc. while the console still targets the selected agent

The product is a provider-agnostic physical control surface for Codex, Claude
Code, and future coding agents.

---

## 2. Hardware

### 2.1 Base device

- **Handyman v2**
- Built-in controller: **RP2040-Zero**
- QMK / Remap compatible
- 22 MX-compatible switches
- Per-key addressable RGB LEDs
- Rotary encoders / scroll input
- USB connection to Mac

**No additional Raspberry Pi is required for v1.**

### 2.2 Responsibility of the RP2040-Zero

The RP2040 should stay intentionally simple.

It is responsible for:

- Reading key presses
- Reading encoder / wheel input
- Sending device events to the host
- Receiving LED commands from the host
- Controlling RGB LEDs

It should **not** contain Codex- or Claude-specific logic.

---

## 3. System Architecture

```text
┌─────────────────────────────────────┐
│ Handyman v2                         │
│                                     │
│ RP2040-Zero                         │
│ ├─ Keys / Encoders / Wheel          │
│ ├─ QMK                              │
│ └─ RGB LEDs                         │
└──────────────────┬──────────────────┘
                   │ USB
                   │ Keyboard HID (v1 input)
                   │ Raw HID (LED / later input)
                   ▼
┌─────────────────────────────────────┐
│ Mac                                 │
│                                     │
│ Agent Bridge (Python)               │
│ ├─ Device Adapter                   │
│ ├─ Agent Registry                   │
│ ├─ State Machine                    │
│ ├─ Approval Queue                   │
│ ├─ Session Manager                  │
│ ├─ LED Controller                   │
│ ├─ Codex Adapter                    │
│ └─ Claude Adapter                   │
└──────────────┬─────────────┬────────┘
               │             │
               ▼             ▼
           Codex          Claude Code
               │             │
               └──────┬──────┘
                      ▼
               Repo / Worktree
```

---

## 4. Main Design Principle

The **Agent Bridge is the source of truth**.

The device only reports physical operations and displays state.

```text
Physical Input
    ↓
Agent Bridge
    ↓
Semantic Event
    ↓
Codex / Claude
```

And in the reverse direction:

```text
Codex / Claude Event
    ↓
Agent Bridge
    ↓
Common Agent State
    ↓
LED State
    ↓
Handyman
```

This keeps the firmware independent from individual AI providers.

---

## 5. Implementation Languages

### 5.1 Host / Bridge

**Python**

Reasons:

- Simple async event handling
- Easy HID / USB integration
- Easy HTTP / WebSocket support
- Convenient subprocess / tmux control
- Suitable for Codex / Claude integration
- Fast iteration for a personal tool
- Can later run on Linux / Raspberry Pi if needed

Likely libraries:

- `asyncio`
- `pydantic`
- `pyyaml`
- `hidapi` / `hid`
- optional `aiohttp` or `FastAPI`
- `subprocess`

### 5.2 Firmware

**QMK / C**

QMK handles:

- Key matrix
- Encoders
- RGB
- USB HID
- Raw HID

---

## 6. What Is an “Agent”?

An Agent Slot is a physical slot on the console.

There are five slots:

```text
[ Agent 1 ] [ Agent 2 ] [ Agent 3 ] [ Agent 4 ] [ Agent 5 ]
```

An agent is modeled as:

```text
Agent
├─ slot
├─ provider
├─ project/repository
├─ worktree
├─ tmux session
├─ provider session id
└─ current state
```

Example:

```yaml
slot: 3
provider: claude
project_path: ~/projects/agent-console
worktree_path: ~/worktrees/agent-console-agent3
tmux_session: agent-3
provider_session_id: abc123
state: running
```

The physical slot is **not permanently tied to Codex or Claude**.

Example:

```text
Agent 1 → Claude / project-a
Agent 2 → Codex  / project-a
Agent 3 → Claude / agent-console
Agent 4 → Codex  / research
Agent 5 → empty
```

---

## 7. Process / Session Model

For v1, each Agent Slot should map to **one tmux session**.

```text
Mac
├─ tmux: agent-1
│  └─ Claude Code
├─ tmux: agent-2
│  └─ Codex
├─ tmux: agent-3
│  └─ Claude Code
├─ tmux: agent-4
│  └─ Codex
└─ tmux: agent-5
   └─ empty
```

Why tmux:

- Sessions survive terminal window changes
- The bridge can target a session explicitly
- Easy to focus / send commands / inspect sessions
- Supports multiple agents cleanly

For agents operating on the same repository, prefer separate **git worktrees**.

```text
repository/
├─ worktree-agent-1/
├─ worktree-agent-2/
└─ worktree-agent-3/
```

This reduces file-write conflicts between concurrent agents.

---

## 8. Common Agent State

Codex and Claude expose different events, but the console should display a common state model.

```python
class AgentState(str, Enum):
    OFF = "off"
    IDLE = "idle"
    RUNNING = "running"
    NEEDS_INPUT = "needs_input"
    NEEDS_APPROVAL = "needs_approval"
    COMPLETED = "completed"
    ERROR = "error"
    INTERRUPTED = "interrupted"
```

### LED mapping

```text
OFF             → LED off
IDLE            → white
RUNNING         → blue
NEEDS_INPUT     → amber
NEEDS_APPROVAL  → amber blinking
COMPLETED       → green
ERROR           → red
INTERRUPTED     → optional purple / red
```

The Agent 1–5 keys are both:

1. Input controls
2. Status indicators

---

## 9. Selected Agent

The bridge maintains one active selection:

```python
selected_agent: int | None
```

Example:

```text
Press Agent 3
    ↓
selected_agent = 3
```

Subsequent operations act on Agent 3:

```text
Diff
    ↓
Show Agent 3 diff

Terminal
    ↓
Show Agent 3 terminal

Stop
    ↓
Stop Agent 3

Retry
    ↓
Retry Agent 3
```

This avoids needing dedicated Diff / Stop buttons per agent.

---

## 10. Physical UI

### 10.1 Primary concept

The device is **Agent-first**.

The top five keys are permanently assigned to the five agent slots.

The closest / front keys are reserved for the highest-frequency decisions:

```text
[ APPROVE ] [ REJECT ] [ STOP ]
```

The three rotary inputs are conceptually:

```text
Agent Select
Task / Approval Select
Scroll
```

### 10.2 Current main key roles

The exact Remap keycodes should live in configuration rather than business logic.

Current semantic roles are:

```text
Agent 1
Agent 2
Agent 3
Agent 4
Agent 5

New
Prompt
Focus
Diff
Terminal

Plan
Implement
Review
Test
Retry
Git
Voice
Model
Reasoning

Confirm visible choice
Back
Stop
```

### 10.3 Encoder roles

#### Agent Select

```text
turn left   → previous agent
turn right  → next agent
press       → focus selected agent
```

#### Task / Choice Select

```text
turn left   → previous task / visible choice
turn right  → next task / visible choice
press       → open detail
```

#### Scroll

```text
turn        → scroll current diff / log
press       → jump to latest / current position
```

---

## 11. Current Remap Strategy

For v1, the existing Remap configuration is used as the physical input transport.

Example:

```text
F13 → Agent 1
F14 → Agent 2
F15 → Agent 3
F16 → Agent 4
F17 → Agent 5

F20 → confirm the highlighted provider UI choice
F19 → back / Escape
F18 → toggle explicit navigation mode
Ctrl+F17 → open the selected provider's native model selector
Ctrl+F18 → open the selected provider's native reasoning-effort selector
```

Additional buttons can use unused combinations such as:

```text
Shift + F13
Shift + F14
...
Ctrl + F13
...
```

The keycode itself should carry **no business meaning**.

The bridge converts it into a semantic event:

```python
"F13" -> AgentSelect(slot=1)
"F20" -> DecisionConfirm()
```

Key mappings must be configurable.

Example:

```yaml
keys:
  F13: agent.select.1
  F14: agent.select.2
  F15: agent.select.3
  F16: agent.select.4
  F17: agent.select.5

  F20: decision.confirm
  F19: decision.back
  F18: decision.mode.toggle
  Ctrl+F17: provider.model.select
  Ctrl+F18: provider.reasoning.select
```

### 11.1 Unified physical-control profiles

The semantic-input milestone moves Agent-only controls to semantic Raw HID events
without moving ordinary keyboard behavior out of QMK/Remap. Each physical
control has one host-owned profile that binds routing, action, LED presentation,
and disconnected behavior:

```yaml
controls:
  key_17:
    key: F20
    action: decision.confirm
    disconnected_behavior: no_op
    led:
      index: 17
      available_color: "#00ff00"
      feedback_color: "#00ff00"
      feedback_duration_ms: 300

  navigation_mode:
    key: F18
    action: decision.mode.toggle
    disconnected_behavior: no_op
    led:
      index: 19

  agent_3:
    key: F15
    action: agent.select.3
    disconnected_behavior: keyboard
    led:
      index: 2
```

Every entry in `controls` causes firmware to emit a provider-neutral semantic
input over Raw HID while the renewable Host lease is active. The same entry
owns its QMK key, action, LED index, and presentation, preventing input bindings
and feedback mappings from becoming independent configuration. Ordinary keys
such as Escape stay in QMK/Remap and are not listed in `controls`.

Before the host has connected and supplied a profile, firmware uses its safe
QMK defaults. On disconnect, each Agent control follows its explicit
`disconnected_behavior` (`keyboard` or `no_op`). Escape, text,
and ordinary application shortcuts should normally remain Keyboard HID so they
continue to reach macOS and tmux without host key injection.

Explicit `route: keyboard`, arbitrary replacement `keycode`, and `fixed_key`
fallback profiles are possible future extensions; they are not accepted by the
current YAML schema.

The current `keymap.yaml` Keyboard HID adapter remains supported while this
semantic device-input path is introduced incrementally.

---

## 12. LED Control

Dynamic LED state requires custom QMK firmware.

The host sends commands such as:

```text
SET_AGENT_STATE 3 NEEDS_APPROVAL
SET_SELECTED_AGENT 3
SET_KEY_STATE APPROVE BLINK_AMBER
```

Conceptually:

```python
led.set_agent(
    slot=3,
    state=AgentState.NEEDS_APPROVAL,
)
```

The firmware maps logical state to physical LED indices.

The bridge should never need to know the exact SK6812 LED layout.

---

## 13. Approval Flow

Permission attention is a first-class workflow, but Deck never approves an
unseen operation.

```text
Claude / Codex
    ↓
Permission request
    ↓
Provider Adapter
    ↓
Agent 3 = NEEDS_APPROVAL
    ↓
Agent 3 LED blinks amber
    ↓
Provider renders its complete native choice UI
```

User presses:

```text
F18 navigation mode, then arrows/wheel and F20 confirm or F19 back
```

Then:

```text
Handyman
    ↓
Bridge
    ↓
tmux sends Enter or Escape to the visible provider UI
```

No Hook decision is returned. This avoids blind or global approval behavior and
preserves provider-specific choices such as one-time versus persistent rules.

---

## 14. Provider Adapters

The application layer should not directly depend on Codex or Claude APIs.

Define a shared interface.

```python
class AgentProvider(Protocol):

    async def start(...): ...
    async def resume(...): ...
    async def send_prompt(...): ...
    async def stop(...): ...

    async def approve(...): ...
    async def reject(...): ...

    async def events(...): ...
```

Implementations:

```text
CodexAdapter
ClaudeAdapter
```

### 14.1 Codex

Expected integration:

- Codex app-server and/or SDK
- Session / thread events
- Task completion
- Errors
- Approval requests

### 14.2 Claude Code

Expected integration:

- Claude Code hooks and/or supported programmatic interface
- Session events
- Permission requests
- Completion / failure
- Stop

Provider-specific events must be normalized into `AgentState`.

---

## 15. Focus / Agent / Diff / Terminal

These operations are host-side UX actions.

### Focus

```text
selected Agent
    ↓
find tmux session / terminal
    ↓
bring terminal window forward
    ↓
switch to selected agent session
```

When no tmux client is attached, Focus opens the configured macOS terminal and
attaches it directly to the selected Agent window. An existing attached client
continues to be reused and switched in place.

### Terminal

Create or focus the fixed `terminal` window in the selected Agent's tmux
session.

### Agent

Return to the Agent process window inside the selected tmux session. Sessions
created by Open Agent Deck use the fixed window name `agent`. Existing sessions
remain compatible by falling back to their lowest-numbered window.

Focus and Agent are intentionally different: Focus moves the tmux client to the
configured session without changing its current window, while Agent selects the
Agent process window after that move.

### Diff

Show the git diff for the selected Agent's worktree.

The exact UI can evolve:

- terminal `git diff`
- `delta`
- VS Code
- dedicated diff viewer

The bridge should expose a semantic `view.diff` action and keep the UI implementation replaceable.

---

## 16. “New Agent” Flow

When a slot is empty:

```text
Select Agent 5
    ↓
New
```

The bridge should eventually support:

1. Choose provider
2. Choose repository / project
3. Create or select worktree
4. Create tmux session
5. Launch Codex / Claude
6. Register provider session ID
7. Set state to IDLE / RUNNING

Initial v1 may use a config file instead of interactive project selection.

### 16.1 Configuration ownership

`agents.yaml` is the persistent source of truth for slot assignment. The bridge
may read or explicitly edit it through a CLI or future GUI, but it must not
infer a provider from processes running inside tmux or write inferred state
back to YAML. Users remain free to operate inside a tmux session without the
bridge rewriting configuration.

Each configured slot records at least:

```yaml
agents:
  2:
    provider: claude
    project_path: ~/work/my-project
    worktree_path: ~/worktrees/my-project/feature-a  # optional
    tmux_session: agent-2
```

The launch directory is resolved as `worktree_path`, then `project_path`. If
neither is configured or the selected directory does not exist, session
creation is rejected. The CLI can select an existing worktree or explicitly
create a new branch and worktree. It never deletes a Git worktree automatically;
if a later provider/session/configuration step fails, the new worktree remains
available for inspection and explicit reuse.

The configured provider selects the initial executable (`codex` or `claude`).
When the tmux session is absent, the bridge creates it with an `agent` window in
the resolved directory and launches that provider there. An existing session is
never restarted or given a duplicate provider process.

### 16.2 CLI and GUI use the same application operations

The intended CLI surface is:

```text
agent-console agent create <slot> [--provider <provider>] [--project <path>]
agent-console agent create <slot> --provider <provider> --project <path> \
  --new-worktree <path> --branch <new-branch>
agent-console agent start <slot>
agent-console agent focus <slot>
agent-console agent show <slot>
agent-console agent list
agent-console agent stop <slot>
agent-console agent remove <slot>
```

`create` first offers to install a missing provider-wide dynamic hook through a
dedicated configuration port, then safely edits the user configuration and
creates the session. Hook installation backs up an existing provider JSON file,
preserves unrelated entries, and is reused by later Agents of that provider.
When provider or project is omitted, the CLI uses the setup-time default
provider and resolves the current working directory respectively. Explicit
arguments remain authoritative.
`start` never changes provider hook configuration and starts a configured but
absent session. `focus`, `show`, and `list` are
non-destructive. `stop` terminates only the tmux session and its processes;
`remove` clears the slot assignment. Neither operation deletes a project,
worktree, branch, or uncommitted files.

After `create` or `remove` commits `agents.yaml`, the CLI sends a localhost
control request to the persistent Bridge. The Bridge reloads all slots under the
same manager state lock, preserves runtime state for unchanged providers, and
publishes a fresh LED snapshot without restarting HID, hooks, or the service.

A future GUI collects the same slot, provider, project, and optional worktree
values and invokes the same application use cases. YAML remains inspectable and
manually editable rather than becoming a private GUI database.

### 16.3 Occupied slots and replacement

Creating an Agent in an occupied slot is rejected by default. The CLI points to
the existing Agent, and the GUI offers to open it. A future explicit `--replace`
or “End and replace” action may:

1. Warn when the existing Agent is running.
2. Terminate the existing tmux session only after confirmation.
3. Preserve all project and worktree files.
4. Save the new assignment and create its session.
5. Avoid leaving YAML pointing at a session that failed to start.

Automatic replacement, automatic worktree deletion, and provider detection by
tmux process inspection are out of scope.

---

## 17. Repository Structure

The target repository structure keeps the Apache-2.0 host in this repository
and adds the protocol specification during Phase 5:

```text
open-agent-deck/
├── README.md
├── docs/
│   ├── AGENT_DECK_DESIGN.md
│   └── protocol/
├── pyproject.toml
│
├── src/
│   └── agent_console/
│       ├── main.py
│       │
│       ├── domain/
│       │   ├── agent.py
│       │   ├── events.py
│       │   ├── state.py
│       │   └── approval.py
│       │
│       ├── application/
│       │   ├── agent_manager.py
│       │   ├── approval_manager.py
│       │   ├── event_router.py
│       │   └── session_manager.py
│       │
│       ├── providers/
│       │   ├── base.py
│       │   ├── codex.py
│       │   └── claude.py
│       │
│       ├── device/
│       │   ├── keyboard_input.py
│       │   ├── raw_hid.py
│       │   └── led_controller.py
│       │
│       ├── host/
│       │   ├── tmux.py
│       │   ├── terminal.py
│       │   └── git.py
│       │
│       └── infrastructure/
│           ├── config.py
│           └── logging.py
└── tests/
```

QMK-derived code, build instructions, and matching UF2 releases live in a
separately distributed GPL-3.0-or-later repository:

```text
open-agent-deck-firmware/
├── README.md
├── LICENSE
└── keyboards/
    └── handyman/
```

The Python package does not bundle the firmware or QMK source. Both projects
implement the documented Raw HID protocol, which remains provider-neutral.

This is intentionally lightweight hexagonal architecture:

```text
Domain
  ↑
Application
  ↑
Providers / Device / Host adapters
```

Provider and device implementation details should stay outside the domain.

---

## 18. Configuration

Example `agents.yaml`:

```yaml
agents:
  1:
    provider: claude
    project_path: ~/projects/product-a
    worktree_path: ~/worktrees/product-a-agent1
    tmux_session: agent-1

  2:
    provider: codex
    project_path: ~/projects/product-a
    worktree_path: ~/worktrees/product-a-agent2
    tmux_session: agent-2

  3:
    provider: claude
    project_path: ~/projects/agent-console
    worktree_path: ~/worktrees/agent-console-agent3
    tmux_session: agent-3

  4:
    provider: codex
    project_path: ~/projects/research
    tmux_session: agent-4

  5:
    provider: null
```

Example `keymap.yaml`:

```yaml
keys:
  F13: agent.select.1
  F14: agent.select.2
  F15: agent.select.3
  F16: agent.select.4
  F17: agent.select.5

  F20: decision.confirm
  F19: decision.back
```

The remaining current Remap mappings can be filled in once finalized.

---

## 19. Development Phases

### Phase 1 — Device input

Goal:

```text
Press Agent 3
    ↓
Python
    ↓
AgentSelect(slot=3)
```

No Codex / Claude integration yet.

### Phase 2 — Agent Registry + tmux

Implement:

- Agent 1–5 selection
- selected agent state
- Focus
- Terminal
- Diff

### Phase 3 — Claude integration

Normalize:

```text
RUNNING
IDLE
COMPLETED
NEEDS_APPROVAL
ERROR
```

### Phase 4 — Codex integration

Map Codex events into the same state model.

### Phase 5 — QMK / Raw HID / RGB

Create the separately distributed `open-agent-deck-firmware` repository and
fork the Handyman QMK firmware there. Keep QMK-derived source and firmware
artifacts out of this Apache-2.0 host repository. Publish its GPL-3.0-or-later
license, upstream notices, build instructions, and source corresponding to each
UF2 release.

Maintain the provider-neutral Raw HID protocol in this host repository. The v1
draft is defined in `docs/protocol/raw-hid-v1.md`; implement it in both projects
and stabilize it through host/firmware interoperability tests.

Implement:

```text
Mac Python
    ↓ Raw HID
RP2040-Zero
    ↓
per-key LED state
```

After stabilizing device output, add bidirectional semantic input and unified
physical-control profiles. Reserve device-to-host message types for control
press/release events; do not encode provider names or macOS keycodes into those
semantic messages.

First target:

```text
Python:
set Agent 1 LED blue
set Agent 2 LED green
set Agent 3 LED amber
```

### Phase 6 — Permission attention and explicit UI navigation

Complete the full loop:

```text
Agent asks for approval
    ↓
LED amber
    ↓
provider native UI remains visible
    ↓
explicit navigation mode and confirm
    ↓
agent continues
```

### Phase 7 — New Agent / Worktree automation

Automate:

- Provider selection
- Worktree creation
- tmux creation
- Agent launch

### Phase 8 — macOS background service

Run the bridge as a per-user launchd service so normal operation does not
require a dedicated tmux session or open terminal. The service owns provider
hooks, Raw HID, and keyboard monitoring and starts at login.

Because launchd runs outside tmux, host actions resolve the most recently active
attached tmux client at action time. With no attached client, only the requested
tmux action fails; lifecycle monitoring remains available. Service installation
stores an explicit configuration directory and executable path in the generated
LaunchAgent. Configuration, Agent sessions, and project/worktree data are never
removed by service uninstall.

The user-facing `agent-console open` command prepares a reserved `status` window
inside the reusable `deck` session, runs `agent-console agent list` once, leaves
a login shell, and attaches macOS Terminal to that window. Reopening respawns the
same managed window under a process-scoped filesystem advisory lock; configured Agent windows are not
modified. The display session and managed window use the user's home directory
as a stable working directory rather than inheriting the caller's cwd. This gives the background bridge a visible attached client without restoring a
dedicated bridge process or mixing display-session lifecycle with configured
Agent-session lifecycle. The display-session name may be overridden, while the
product default is macOS Terminal, with WezTerm available through an explicit
CLI override or user configuration. The interactive `agent-console setup` flow
writes that preference, initializes editable configuration when necessary,
writes the selected discovered Raw HID device, displays a confirmation summary,
installs or refreshes the launchd service, and then runs read-only diagnostics.
Machine-local choices live in `setup.yaml` so setup does not rewrite the public
or hand-edited `agents.yaml` and `keymap.yaml` sources. Interactive waits expose
visible progress rather than leaving a blank terminal. Missing Accessibility is
handled as an onboarding step: setup opens the relevant System Settings pane on
request, identifies the exact executable, stops the Bridge and waits for its
semantic-control lease to expire before permission changes. Setup does not
recheck process-cached Accessibility after the user change; it leaves the service
stopped and directs the user to run `agent-console service start`. That fresh
service process exits successfully
before Raw HID activation when permission is unavailable. A running event tap must never be used as the permission-removal
test path; runtime user-disable events terminate keyboard monitoring instead of
re-enabling the tap. Failed Doctor checks keep setup in a guided remediation loop:
the user follows the printed fix, reruns diagnostics with Enter, or explicitly
skips the unresolved item for now. The flow concludes with actionable terminal,
first-Agent, and provider-hook trust instructions.
Provider hooks remain deferred until `agent create`, when the slot's provider
is known. Non-interactive setup requires an explicit terminal choice.

While tmux output is active, a background monitor observes attached-client
transitions. A transition from one-or-more clients to none clears selection and
navigation presentation but deliberately preserves configured sessions,
provider processes, and lifecycle states. Query failures do not infer detach.

The service has two initial distribution forms:

- A source installation through `uv tool`, requiring Python 3.13 and granting
  background Accessibility access to that installation's interpreter.
- An unsigned standalone `agent-console` binary containing Python and runtime
  dependencies. It retains the same CLI and LaunchAgent lifecycle while giving
  Accessibility access to a dedicated executable. Users may need to override
  Gatekeeper manually on first use.

The standalone build should be proven in directory form before a one-file
artifact is produced. Build tooling must satisfy the dependency-license policy,
bundle default YAML resources plus macOS Quartz and hidapi native dependencies,
and be built/tested separately for every supported macOS architecture.

The unpacked runtime is installed atomically at
`~/Library/Application Support/Open Agent Deck/bin`; the CLI is exposed through
`~/.local/bin/agent-console`. The installer must never add a development
`dist` directory to PATH, silently replace an unrelated CLI entry, or mutate
configuration, logs, Agent sessions, projects, and worktrees. A replaced source
installation entry remains recoverable, and launchd is reinstalled separately
so its plist records the stable executable path.

The read-only `agent-console doctor` use case depends on a diagnostic probe
port. Its macOS adapter inspects the active executable, complete YAML parsing,
Accessibility preflight, external CLI versions, launchd status, Raw HID
enumeration, and provider-hook routing references. Results are typed as
PASS/WARN/FAIL and contain optional remediation text. Inspection must not
request permissions, open the HID interface, rewrite provider JSON, or mutate
service/configuration state; provider trust and live hook delivery remain
manual checks.

A signed and notarized menu-bar `.app` may replace this adapter later to provide
the smoothest permission onboarding and graphical status/configuration UI. It is
not required merely to remove the end-user Python dependency.

---

## 20. First Milestone

The first meaningful end-to-end milestone is intentionally small:

```text
1. Press Agent 3 on Handyman
2. Python receives AgentSelect(slot=3)
3. Bridge sets selected_agent = 3
4. Bridge sends LED command
5. Agent 3 key changes color
```

Once this loop works, device input and device output are both proven.

Then Codex and Claude can be connected to the same event/state system.

---

## 21. Non-goals for v1

Do not initially build:

- Separate Raspberry Pi Zero 2 W bridge
- GUI dashboard
- Wireless device support
- Complex on-device menus
- Dynamic project selection UI
- Automatic multi-agent orchestration
- Embedded Codex / Claude execution on the RP2040

Keep v1 focused on:

> **Handyman v2 ⇄ Python Bridge ⇄ Codex / Claude sessions**

---

## 22. Final Product Definition

The completed system is:

> A physical five-slot AI coding-agent console built on Handyman v2, where each slot represents one Codex or Claude Code work session. The device provides direct agent selection, task controls, approval / rejection / stop actions, diff and terminal access, rotary navigation, and live RGB status feedback, while a Python bridge on macOS manages provider sessions, tmux/worktrees, device state, and provider-specific integrations.
