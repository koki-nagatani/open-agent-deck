---
name: review-agent-deck
description: Review Open Agent Deck changes as an independent, read-only reviewer before milestone commits or releases. Use after feature vertical slices and whenever changes affect domain/application ports, YAML compatibility, CLI or packaging behavior, dependencies/licenses, tmux/subprocess, HID/device I/O, macOS permissions, background processes, or provider adapters. Skip routine review for trivial prose-only edits unless explicitly requested.
---

# Review Open Agent Deck

Review the current change set independently. Find actionable defects and risks; do not edit files, commit, push, or implement fixes.

## Workflow

1. Read `docs/AGENT_DECK_DESIGN.md` and the files relevant to the change.
2. Read `docs/DEPENDENCY_LICENSE_POLICY.md` when dependencies, packaging, firmware, or licenses change.
3. Inspect `git status --short`, tracked diffs against `HEAD`, and every relevant untracked file. Do not assume `git diff` includes untracked files.
4. Review behavior and boundaries before style. Trace each changed semantic action from input through application logic to its output port and adapter.
5. Run the applicable checks without modifying tracked files:

```bash
uv run ruff check .
uv run ruff format --check .
uv run python -m unittest discover -s tests
git diff --check
```

6. Run `uv build --wheel` when package metadata, CLI entry points, dependencies, or packaged resources change. Inspect the wheel when resource inclusion or license metadata matters.
7. Report findings only. If no findings exist, state that explicitly and mention any validation gap.

## Review checklist

- Confirm the change satisfies its stated acceptance criteria and does not claim functionality that remains simulated.
- Preserve the dependency direction: domain must not depend on application or adapters; application must use ports rather than concrete external adapters.
- Keep provider, tmux, terminal, keyboard, HID, filesystem configuration, and macOS details outside the domain.
- Check selection and state transitions, empty slots, missing configuration, invalid actions, and external command failures.
- Verify default configuration remains usable and user configuration remains private, overrideable, and backward compatible.
- Review CLI names, help, exit behavior, diagnostics, and README examples for semantic accuracy.
- For subprocesses, prohibit `shell=True`; verify argument boundaries, exact target selection, error preservation, blocking behavior, executable discovery, and platform assumptions.
- For HID/device input, verify device identity, event normalization, disconnect/reconnect behavior, permissions, and untrusted input handling.
- For background processes, verify shutdown, cancellation, signal handling, ownership, logging, and recovery.
- Require tests at port boundaries and for normal, invalid, and external-failure paths. Do not accept mocks that erase the behavior being tested.
- Confirm new direct and transitive dependencies comply with `docs/DEPENDENCY_LICENSE_POLICY.md` and are recorded there.
- Keep original project code Apache-2.0. Flag QMK-derived or other differently licensed code for explicit separation and attribution.
- Verify defaults, `LICENSE`, `NOTICE`, and other runtime resources are present in built artifacts when packaging changes.

## Severity

- `blocker`: likely data loss, credential exposure, command execution vulnerability, license violation, or wholly unusable release.
- `high`: incorrect primary behavior, architecture inversion, unsafe external interaction, or major regression.
- `medium`: meaningful edge-case failure, misleading diagnostics or CLI semantics, compatibility issue, or important missing test.
- `low`: localized maintainability, clarity, documentation, or minor test issue with limited user impact.

Do not inflate severity for formatting or preferences already enforced mechanically.

## Output

Order findings by severity and use this exact shape for each finding:

```text
severity: blocker | high | medium | low
location: path/to/file.py:line
reason: concrete failure mode and evidence
suggestion: smallest viable correction
```

After findings, list:

```text
validation:
- checks actually run and their results
- gaps caused by missing hardware, software, permissions, or external services
```

Do not provide a general summary before findings. Do not praise the implementation. Keep suggestions minimal and leave implementation decisions to the parent agent.
