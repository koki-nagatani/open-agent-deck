# Provider hooks and physical controls

This document records the official Codex and Claude Code hook surfaces that are
relevant to Open Agent Deck. Provider APIs change independently of this
project, so verify the linked official references before extending an adapter.

Last verified: 2026-08-09.

## What hooks are good at

Hooks report semantic lifecycle events: a session started, a tool is about to
run, permission is required, or a turn stopped. They are the preferred boundary
for Agent state and decisions because the meaning survives terminal layout and
keybinding changes.

Open Agent Deck currently uses provider hooks for:

- lifecycle state (`IDLE`, `RUNNING`, `COMPLETED`, `ERROR`, and `OFF`);
- attention state (`NEEDS_INPUT` and `NEEDS_APPROVAL`); and
- attention-only `PermissionRequest` state while the provider retains its native UI.

It does not currently implement provider-neutral multi-choice input.

## Codex

Codex currently exposes command lifecycle hooks. `agent-console codex hook`
reads their JSON stdin and relays only the event name to the local Deck
listener; tool input and other session fields are intentionally not forwarded.
Deck starts each configured provider with `AGENT_DECK_SLOT`. A single global
Codex command hook reads that environment variable, allowing multiple Codex
Agents—even in the same repository—to route events without per-slot hooks.
Codex runs matching hooks from every applicable user, project, TOML, and plugin
source. Replace or disable all legacy Deck `--slot N` relays and confirm in
`/hooks` that only the intended dynamic Deck relay remains.

| Phase | Official events | Current Deck use |
| --- | --- | --- |
| Session | `SessionStart`, `SessionEnd` | `IDLE`, then `OFF` |
| Prompt and tools | `UserPromptSubmit`, `PreToolUse`, `PostToolUse` | `RUNNING` |
| Decisions | `PermissionRequest` | `NEEDS_APPROVAL`; no hook decision |
| Turn and agents | `Stop`, `SubagentStart`, `SubagentStop` | `Stop` becomes `COMPLETED` |
| Context | `PreCompact`, `PostCompact` | Not consumed |

Only command handlers run at present. Matching commands can run concurrently,
and non-managed hooks must be reviewed and trusted in Codex with `/hooks`.

Although `PermissionRequest` can return allow or deny, Deck cannot display the
command, reason, or full native choices on the physical device. Deck therefore
returns no decision and lets Codex render its native UI. Physical controls may
navigate that UI only in explicit navigation mode after the user reads it.

References:

- [Codex hooks](https://learn.chatgpt.com/docs/hooks)
- [Codex advanced configuration](https://developers.openai.com/codex/config-advanced)
- [Codex configuration reference](https://developers.openai.com/codex/config-reference)

## Claude Code

Claude Code supports command, HTTP, MCP-tool, prompt, and agent hook handlers,
although each event supports only a documented subset. Open Agent Deck uses
command hooks that relay minimal event metadata to localhost using the
Deck-provided `AGENT_DECK_SLOT`. Fixed-slot HTTP hooks remain compatible but
should be replaced before configuring multiple Claude Agents. Claude merges
user, project, local, managed, and plugin hook sources; inspect `/hooks` and
remove or disable every duplicate legacy Deck relay.

The table lists the official events most relevant to Deck, not every Claude
Code event. See the official reference for the complete, current list.

| Area | Relevant official events | Current Deck use |
| --- | --- | --- |
| Session and setup | `SessionStart`, `Setup`, `SessionEnd` | `SessionEnd` becomes `OFF`; `SessionStart` is not consumed by the current configuration |
| Prompt and turn | `UserPromptSubmit`, `UserPromptExpansion`, `Stop`, `StopFailure` | `UserPromptSubmit` → `RUNNING`; `Stop` → `COMPLETED`; `StopFailure` → `ERROR`; `UserPromptExpansion` is not consumed |
| Tools | `PreToolUse`, `PostToolUse`, `PostToolUseFailure`, `PostToolBatch` | The first three become `RUNNING`; `PostToolBatch` is not consumed |
| Permission | `PermissionRequest`, `PermissionDenied` | `PermissionRequest` becomes `NEEDS_APPROVAL` without deciding; `PermissionDenied` is not consumed |
| User input | `Elicitation`, `ElicitationResult`, `Notification` | Notifications can update attention state; elicitation is not implemented |
| Agents and tasks | `SubagentStart`, `SubagentStop`, `TeammateIdle`, `TaskCreated`, `TaskCompleted` | Not consumed |
| Context and configuration | `PreCompact`, `PostCompact`, `ConfigChange`, `InstructionsLoaded`, `CwdChanged`, `FileChanged` | Not consumed |
| Worktrees | `WorktreeCreate`, `WorktreeRemove` | Not consumed |

`Elicitation` is the closest official primitive to physical option selection.
It fires when an MCP server requests user input and can return `accept`,
`decline`, or `cancel` plus form field values. A future Claude adapter could map
a small enum schema to next/previous/confirm/cancel controls. It must preserve
the requested schema, elicitation ID and mode, selected value, and cancellation semantics; it
cannot be treated as another binary approval.

This does not mean every interactive list shown by Claude Code produces an
`Elicitation` event. Only documented provider events should drive semantic
controls. Terminal-only dialogs remain UI navigation.

References:

- [Claude Code hooks reference](https://code.claude.com/docs/en/hooks)
- [Claude Code hooks guide](https://code.claude.com/docs/en/hooks-guide)

## Choices and scrolling

Choices and scrolling require two different adapters:

```text
provider hook -> semantic request -> choice/approval application port
encoder/key    -> navigation action -> tmux or terminal UI adapter
```

- **Semantic choice:** use a provider API only when it exposes the options and
  accepts a structured response. Claude Code MCP elicitation is a candidate;
  Codex has no equivalent hook in the currently documented surface.
- **UI choice navigation:** next, previous, confirm, and cancel can be sent to a
  known terminal UI, but this is provider/version/keymap dependent. It should be
  an optional adapter, not domain behavior.
- **Scrolling:** scroll up/down or page up/down is terminal navigation, not a
  lifecycle hook. Implement it through the selected tmux pane or a dedicated
  popup/pager adapter.

Blindly sending keys to a tmux pane is risky: the same key may scroll a list,
move a cursor, or become prompt input depending on the foreground program. A
safe first milestone is scrolling Deck-owned diff/log popups. Provider TUI
navigation should require an explicit navigation mode and have adapter-specific
tests.

## Suggested roadmap

1. Add provider-neutral navigation actions: up, down, page up, page down,
   confirm, and cancel.
2. Implement them first for Deck-owned tmux popups, where context is known.
3. Prototype Claude Code `Elicitation` for small enum choices behind a
   provider-specific adapter.
4. Keep Codex permission hooks attention-only until Deck can present the full
   decision context; do not approve unseen actions or parse terminal pixels.
5. Evaluate provider TUI key injection separately and keep a normal keyboard
   fallback for unsupported versions or screens.
