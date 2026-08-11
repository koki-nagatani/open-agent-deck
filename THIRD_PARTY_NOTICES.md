# Third-party notices for the macOS standalone distribution

The Open Agent Deck macOS standalone distribution bundles the following
third-party runtimes. Their license texts are shipped in the `licenses`
directory beside the executable.

| Component | Version | License file |
| --- | --- | --- |
| CPython | 3.13.9 | `licenses/PYTHON-3.13.9.txt` |
| PyYAML | 6.0.3 | `licenses/PYYAML-6.0.3.txt` |
| PyObjC | 12.2.1 | `licenses/PYOBJC-12.2.1.txt` |
| hidapi / cython-hidapi | 0.15.0 | `licenses/HIDAPI-0.15.0-BSD.txt` |
| OpenSSL | 3.0.21 | `licenses/OPENSSL-3.0.21.txt` |
| freeze-core | build-pinned by cx_Freeze 8.6.4 | `frozen_application_license.txt` |

Open Agent Deck uses hidapi under its BSD-3-Clause alternative, as recorded in
`docs/DEPENDENCY_LICENSE_POLICY.md`.
