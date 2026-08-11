#!/bin/sh
set -eu

usage() {
  cat <<'EOF'
Usage: demo-autoplay.sh [--root DIRECTORY] [--startup-wait SECONDS]
                        [--typing-delay SECONDS]

Autoplay an installed Open Agent Deck demo with Codex in slot 1 and Claude
Code in slot 2. Both slots must be empty. Existing Agent configuration and
sessions are never stopped or replaced.

The demo installs or reuses each provider's shared Deck hook, opens provider
model selectors, requests one visible Codex approval for a marker file on the
Desktop, and switches between the two Agents. It intentionally leaves both
Agents running after the demo.
EOF
}

demo_root=${AGENT_DECK_DEMO_ROOT:-"${HOME:?HOME must be set}/agent-deck-demo"}
startup_wait=${AGENT_DECK_DEMO_STARTUP_WAIT:-3}
typing_delay=${AGENT_DECK_DEMO_TYPING_DELAY:-0.005}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --root)
      if [ "$#" -lt 2 ]; then
        echo "--root requires a directory" >&2
        exit 2
      fi
      demo_root=$2
      shift 2
      ;;
    --startup-wait)
      if [ "$#" -lt 2 ]; then
        echo "--startup-wait requires seconds" >&2
        exit 2
      fi
      startup_wait=$2
      shift 2
      ;;
    --typing-delay)
      if [ "$#" -lt 2 ]; then
        echo "--typing-delay requires seconds" >&2
        exit 2
      fi
      typing_delay=$2
      shift 2
      ;;
    -h | --help)
      usage
      exit 0
      ;;
    *)
      echo "unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

case "$startup_wait" in
  '' | *[!0-9]*)
    echo "--startup-wait must be a non-negative integer" >&2
    exit 2
    ;;
esac
if ! printf '%s\n' "$typing_delay" | grep -Eq '^[0-9]+([.][0-9]+)?$'; then
  echo "--typing-delay must be a non-negative number" >&2
  exit 2
fi

for executable in agent-console tmux codex claude wezterm /usr/bin/osascript; do
  if ! command -v "$executable" >/dev/null 2>&1; then
    echo "required command was not found: $executable" >&2
    exit 1
  fi
done
if [ "$(uname -s)" != "Darwin" ]; then
  echo "this visual autoplay requires macOS, WezTerm, and System Events" >&2
  exit 1
fi

slot_provider() {
  agent-console agent list | awk -v slot="$1" '$1 == slot { print $2; exit }'
}

for slot in 1 2; do
  provider=$(slot_provider "$slot")
  if [ "$provider" != "-" ]; then
    echo "Agent slot $slot is already configured for $provider." >&2
    echo "Stop and remove it, or edit this script to use different slots." >&2
    exit 1
  fi
done

codex_project=$demo_root/codex
claude_project=$demo_root/claude
mkdir -p "$codex_project" "$claude_project"

step() {
  printf '\n=== %s ===\n' "$1"
}

type_prompt() {
  session=$1
  buffer=$2
  prompt=$3
  target="=$session:^"
  echo "Typing the Agent prompt into tmux $session..."
  printf '%s\n' "$prompt" | fold -w 1 | while IFS= read -r character; do
    printf '%s' "$character" | tmux load-buffer -b "$buffer" -
    tmux paste-buffer -b "$buffer" -t "$target"
    sleep "$typing_delay"
  done
  tmux delete-buffer -b "$buffer" 2>/dev/null || true
  tmux send-keys -t "=$session:^" Enter
}

open_command_window() {
  /usr/bin/open -gja WezTerm
  sleep 1
  pane_id=$(wezterm cli spawn \
    --new-window \
    --cwd "$demo_root")
  /usr/bin/open -a WezTerm
  sleep 0.5
  wezterm cli activate-pane --pane-id "$pane_id"
  raise_wezterm_window current
  printf '%s\n' "$pane_id"
}

raise_wezterm_window() {
  target=$1
  /usr/bin/osascript - "$target" <<'APPLESCRIPT'
on run argv
set targetWindow to item 1 of argv
tell application "System Events"
  tell application process "wezterm-gui"
    set frontmost to true
    if targetWindow is "agent" and exists window "tmux" then
      tell window "tmux"
        perform action "AXRaise"
      end tell
    end if
  end tell
end tell
end run
APPLESCRIPT
}

type_command() {
  pane_id=$1
  command_text=$2
  wezterm cli activate-pane --pane-id "$pane_id"
  printf '%s\n' "$command_text" | fold -w 1 | while IFS= read -r character; do
    wezterm cli send-text --pane-id "$pane_id" --no-paste -- "$character"
    sleep "$typing_delay"
  done
  printf '\r' | wezterm cli send-text --pane-id "$pane_id" --no-paste
}

shell_quote() {
  printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"
}

wait_for_session() {
  session=$1
  attempt=0
  while ! tmux has-session -t "=$session" 2>/dev/null; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 120 ]; then
      echo "timed out waiting for tmux session: $session" >&2
      exit 1
    fi
    sleep 0.25
  done
}

wait_for_pane_text() {
  session=$1
  expected=$2
  attempt=0
  while ! tmux capture-pane -p -t "=$session:^" | grep -Fq "$expected"; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 80 ]; then
      echo "timed out waiting for '$expected' in tmux $session" >&2
      exit 1
    fi
    sleep 0.25
  done
}

wait_for_codex_selectors_to_close() {
  session=$1
  attempt=0
  while tmux capture-pane -p -t "=$session:^" \
    | grep -Eq 'Select Model and Effort|Select Reasoning Level'; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 80 ]; then
      echo "timed out waiting for the Codex selectors to close" >&2
      exit 1
    fi
    sleep 0.25
  done
}

open_codex_model_selector() {
  session=$1
  press_key Ctrl+F17
  attempt=0
  while ! tmux capture-pane -p -t "=$session:^" \
    | grep -Fq "Select Model and Effort"; do
    screen=$(tmux capture-pane -p -t "=$session:^")
    if printf '%s\n' "$screen" | grep -Fq "/model  choose what model"; then
      # Installed Hosts before this fix used Tab, Tab to submit /model. Codex
      # 0.147 can leave that command at its completion menu, so finish it.
      tmux send-keys -t "=$session:^" Enter
    fi
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 80 ]; then
      echo "timed out opening the Codex model selector" >&2
      exit 1
    fi
    sleep 0.25
  done
}

# macOS virtual key codes for the default Deck controls. System Events emits a
# real global keyboard event, so the running Bridge handles exactly the same
# input path as the physical keys. agent-console simulate is only a local
# routing diagnostic and intentionally is not used here.
press_key() {
  case "$1" in
    F13) key_code=105; modifiers='' ;;
    F14) key_code=107; modifiers='' ;;
    F18) key_code=79; modifiers='' ;;
    F20) key_code=90; modifiers='' ;;
    Ctrl+F17) key_code=64; modifiers=' using {control down}' ;;
    Shift+F14) key_code=107; modifiers=' using {shift down}' ;;
    Up) key_code=126; modifiers='' ;;
    Down) key_code=125; modifiers='' ;;
    *)
      echo "unsupported demo key: $1" >&2
      return 2
      ;;
  esac
  /usr/bin/osascript \
    -e "tell application \"System Events\" to key code $key_code$modifiers"
}

step "Preflight"
agent-console service status
agent-console doctor

step "Open the visible command console"
command_pane_id=$(open_command_window)
sleep 0.5

step "Create Codex Agent 1"
type_command "$command_pane_id" "cd $(shell_quote "$codex_project")"
sleep 0.8
type_command "$command_pane_id" "agent-console agent create 1"
wait_for_session agent-1
sleep "$startup_wait"

step "Open Codex Agent 1 with the Deck focus keys"
press_key F13
sleep 0.3
press_key Shift+F14
sleep 2
raise_wezterm_window agent

step "Open and navigate the Codex model selector"
open_codex_model_selector agent-1
sleep 0.2
press_key Down
sleep 0.15
press_key Up
sleep 0.15
press_key F20
wait_for_pane_text agent-1 "Select Reasoning Level"
sleep 0.2

step "Select the Codex reasoning level"
press_key Down
sleep 0.15
press_key Up
sleep 0.15
press_key F20
wait_for_codex_selectors_to_close agent-1
sleep 0.2
press_key F18
sleep 0.2

step "Request a visible Codex approval"
approval_marker="$HOME/Desktop/open-agent-deck-approved-$$.txt"
codex_prompt="Run only the following shell command using an elevated sandbox-exception tool call. Request user approval, do not try another method, and wait for that approval: /usr/bin/touch '$approval_marker'"
type_prompt agent-1 open-agent-deck-demo-codex "$codex_prompt"
echo "Waiting five seconds so the NEEDS_APPROVAL LED and provider UI are visible."
sleep 5

# F20 is deliberately gated by the Bridge: outside NEEDS_APPROVAL or navigation
# mode it sends no terminal input. Retry so provider response time does not make
# the autoplay depend on one fixed instant.
attempt=0
while [ "$attempt" -lt 60 ]; do
  press_key F20
  attempt=$((attempt + 1))
  sleep 0.25
  if [ -e "$approval_marker" ]; then
    break
  fi
done
if [ -e "$approval_marker" ]; then
  echo "Approval marker created: $approval_marker"
else
  echo "Approval marker was not created within the autoplay window: $approval_marker" >&2
fi

step "Create Claude Agent 2"
type_command "$command_pane_id" "cd $(shell_quote "$claude_project")"
sleep 0.8
type_command "$command_pane_id" \
  "agent-console agent create 2 --provider claude"
wait_for_session agent-2
sleep "$startup_wait"

step "Open Claude Agent 2 with the Deck focus keys"
press_key F14
sleep 0.3
press_key Shift+F14
sleep 2
raise_wezterm_window agent

step "Open and navigate the Claude model selector"
press_key Ctrl+F17
sleep 1
press_key Down
sleep 0.15
press_key Up
sleep 0.15
press_key F20
sleep 0.5
press_key F18
sleep 0.2

step "Run a task in Claude"
claude_prompt='Create hello.py so it prints "Hello from Claude Agent", then run it and report the result.'
type_prompt agent-2 open-agent-deck-demo-claude "$claude_prompt"

# Claude may request permission more than once while writing and running the
# demo file. F20 is gated by the Bridge and reaches Claude only while its
# selected Agent is in NEEDS_APPROVAL, so repeated attempts do not type into a
# normal prompt.
attempt=0
while [ "$attempt" -lt 30 ]; do
  press_key F20
  attempt=$((attempt + 1))
  sleep 0.5
  if tmux capture-pane -p -t '=agent-2:^' | grep -Fq "Cogitated for"; then
    break
  fi
done

step "Switch between both Agents"
press_key F13
sleep 0.3
press_key Shift+F14
sleep 1.5
raise_wezterm_window agent
press_key F14
sleep 0.3
press_key Shift+F14
sleep 0.5
raise_wezterm_window agent

step "Demo complete"
agent-console agent list
cat <<EOF

Both Agents remain running for inspection.

Cleanup when ready:
  agent-console agent stop 1
  agent-console agent remove 1
  agent-console agent stop 2
  agent-console agent remove 2

Demo files remain under:
  $demo_root

The Codex approval marker, when approved, remains at:
  $approval_marker
EOF
