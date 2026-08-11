# Dependency license policy

This project is intended to remain usable as open-source software without
strong-copyleft obligations introduced by its dependencies.

Dependencies under the following licenses are generally acceptable:

- MIT
- BSD-2-Clause and BSD-3-Clause
- Apache-2.0
- ISC
- Python-2.0 / PSF
- CC0-1.0

Dependencies under AGPL, GPL, SSPL, or another strong-copyleft or source-
available license must not be added. LGPL, MPL, EPL, dual-licensed, custom, and
unknown licenses require explicit review before adoption.

Before adding or upgrading a dependency:

1. Verify its license from the upstream repository and distributed package.
2. Check transitive runtime dependencies as well as the direct dependency.
3. Record exceptions and their rationale in this document.
4. Prefer the Python standard library when it provides a clear solution.

This policy governs dependencies. Original project code is licensed under
Apache-2.0. Code derived from separately licensed upstream projects, including
future QMK firmware, must retain and document its applicable upstream license.

## Current dependencies

| Dependency | Scope | License | Reason |
| --- | --- | --- | --- |
| hatchling | build only | MIT | Python package build backend |
| PyYAML | runtime | MIT | YAML configuration parsing |
| PyObjC (Quartz/Core/Cocoa) | optional macOS runtime | MIT | Global keyboard monitoring |
| hidapi (cython-hidapi) | optional device runtime | BSD-3-Clause selected from GPL-3.0-or-later / BSD-3-Clause / original HIDAPI alternatives | Bundled HIDAPI bindings and macOS wheels for Raw HID transport |
| OpenSSL | bundled standalone native runtime | Apache-2.0 | TLS libraries bundled by the pinned freeze runtime |
| cx_Freeze | standalone binary build only | PSF-2.0 | Freezes the CLI and runtime dependencies for Python-free distribution |
| freeze-core | bundled executable bootstrap | MIT | Runtime bootstrap emitted by cx_Freeze |
| ruff | development only | MIT | Linting and formatting |

`hidapi` is deliberately used under its BSD-3-Clause alternative. Its wheel
ships `LICENSE-bsd.txt` alongside the other offered alternatives and has no
Python package dependencies. This exception records the explicit review
required by the policy for a multi-licensed dependency; it does not apply GPL
terms to the host project.

cx_Freeze is version-pinned in the macOS build script and runs only in an
ephemeral build environment. The generated distribution automatically includes
the freeze-core license. Public binary packaging must additionally carry Open
Agent Deck's LICENSE and NOTICE plus the required notices for Python, PyYAML,
PyObjC, and hidapi under its selected BSD-3-Clause alternative.

The macOS standalone build enforces the reviewed runtime versions and license
text hashes. It fetches the official version-pinned CPython license and reads
the remaining texts from their installed distributions before including them
with `THIRD_PARTY_NOTICES.md`. Updating Python or a frozen runtime dependency
therefore requires reviewing and updating both the version and license hash
guards.
