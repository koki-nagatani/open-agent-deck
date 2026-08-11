# Release process

Open Agent Deck has two independently versioned release artifacts:

- Host: `open-agent-deck` / `agent-console`, Apache-2.0, currently `0.1.0`.
- Firmware: Handyman v2 UF2, GPL-3.0-or-later, currently `0.3.5`.

Do not publish a release from a `-dev` repository. Create the public Host and
firmware repositories, review the exact mirrored commits there, and publish
from clean, tagged commits.

## Host release

1. Run the complete validation suite:

   ```bash
   uv run ruff check .
   uv run ruff format --check .
   uv run python -m unittest discover -s tests
   git diff --check
   uv build --wheel
   ```

2. Build and package the unsigned standalone on each advertised architecture:

   ```bash
   ./scripts/build-macos-binary.sh
   ./scripts/package-macos-release.sh
   ```

   The package script derives the architecture from the bundled native HID
   extension, refuses to overwrite an existing archive, verifies the license
   inventory, and writes a neighboring `.sha256` file.

   Verify the checksum from its output directory:

   ```bash
   cd dist/releases
   shasum -a 256 -c open-agent-deck-0.1.0-macos-arm64.zip.sha256
   ```

3. Extract the ZIP into a new directory and verify it as distributed:

   ```bash
   ./install.sh --force-link
   agent-console --help
   agent-console setup
   agent-console service start
   agent-console doctor
   agent-console open
   ```

4. Test on a fresh macOS user when possible. Verify manual Gatekeeper handling,
   Accessibility registration, launchd start/stop, Handyman Raw HID, tmux,
   Codex, Claude Code, setup, Doctor, and uninstall/reinstall.

5. Tag the reviewed Host commit (for example `v0.1.0`) and attach the ZIP and
   checksum. State prominently that the build is unsigned and not notarized.

## Firmware release

1. Run `./scripts/test.sh` and build from the pinned QMK commit and container as
   documented in `docs/BUILDING.md`.
2. Flash the exact candidate UF2 and verify protocol `1.5`, firmware `0.3.5`,
   capabilities `0x001f`, keys, encoders, Remap reset/restore, Agent states,
   approval/rejection, navigation LEDs, reconnect, and shutdown standby.
3. Record the UF2 byte size and SHA-256. Tag the reviewed firmware commit (for
   example `v0.3.5`) and attach the UF2 and checksum to the firmware release.
4. Link the matching Host and firmware releases in both release notes. Keep the
   GPL firmware source and build instructions available with the binary.

## Final publication check

- Both Git worktrees are clean and their remotes target the public repositories.
- README links use public, non-`-dev` URLs.
- Version numbers and protocol vectors agree across code, docs, and artifacts.
- No private paths, credentials, temporary files, test artifacts, or old product
  names are present.
- Host and firmware license/notice files are included in their respective
  distributions.
