import hashlib
import importlib.metadata
import os
import platform
from pathlib import Path

from cx_Freeze import Executable, setup

PROJECT_ROOT = Path(__file__).resolve().parent.parent
EXPECTED_RUNTIME_VERSIONS = {
    "PyYAML": "6.0.3",
    "pyobjc-core": "12.2.1",
    "pyobjc-framework-Cocoa": "12.2.1",
    "pyobjc-framework-Quartz": "12.2.1",
    "hidapi": "0.15.0",
}
EXPECTED_LICENSE_HASHES = {
    "PyYAML": "8d3928f9dc4490fd635707cb88eb26bd764102a7282954307d3e5167a577e8a4",
    "pyobjc-framework-Quartz": (
        "0ca04b07928d4872b9d9bb22187ca0426dd8bfab08f26eada0999a71dc81aaff"
    ),
    "hidapi": "5b4ef7439d2f82a2af57f1fb4a90366dd888a3d56444e5835441dd17ff31c716",
}


def distribution_license(distribution: str, suffix: str) -> Path:
    metadata = importlib.metadata.distribution(distribution)
    matches = [
        metadata.locate_file(file)
        for file in metadata.files or ()
        if str(file).lower().endswith(suffix.lower())
    ]
    if len(matches) != 1:
        raise RuntimeError(
            f"expected one {distribution} license ending in {suffix}, got {matches}"
        )
    path = Path(matches[0])
    actual_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    expected_hash = EXPECTED_LICENSE_HASHES[distribution]
    if actual_hash != expected_hash:
        raise RuntimeError(
            f"{distribution} license SHA-256 changed: expected {expected_hash}, "
            f"got {actual_hash}"
        )
    return path


if platform.python_version() != "3.13.9":
    raise RuntimeError(
        "standalone licensing metadata requires Python 3.13.9, got "
        f"{platform.python_version()}"
    )
for distribution, expected in EXPECTED_RUNTIME_VERSIONS.items():
    actual = importlib.metadata.version(distribution)
    if actual != expected:
        raise RuntimeError(
            f"standalone licensing metadata requires {distribution} {expected}, "
            f"got {actual}"
        )

license_directory = Path(os.environ["AGENT_DECK_LICENSE_DIRECTORY"])
python_license = license_directory / "PYTHON-3.13.9.txt"
if not python_license.is_file():
    raise RuntimeError(f"Python license was not staged: {python_license}")
openssl_license = license_directory / "OPENSSL-3.0.21.txt"
if not openssl_license.is_file():
    raise RuntimeError(f"OpenSSL license was not staged: {openssl_license}")
runtime_licenses = [
    (python_license, "licenses/PYTHON-3.13.9.txt"),
    (openssl_license, "licenses/OPENSSL-3.0.21.txt"),
    (
        distribution_license("PyYAML", "licenses/LICENSE"),
        "licenses/PYYAML-6.0.3.txt",
    ),
    (
        distribution_license("pyobjc-framework-Quartz", "licenses/LICENSE.txt"),
        "licenses/PYOBJC-12.2.1.txt",
    ),
    (
        distribution_license("hidapi", "licenses/LICENSE-bsd.txt"),
        "licenses/HIDAPI-0.15.0-BSD.txt",
    ),
]

setup(
    name="open-agent-deck",
    version="0.1.0",
    options={
        "build_exe": {
            "include_files": [
                (PROJECT_ROOT / "LICENSE", "LICENSE"),
                (PROJECT_ROOT / "NOTICE", "NOTICE"),
                (
                    PROJECT_ROOT / "THIRD_PARTY_NOTICES.md",
                    "THIRD_PARTY_NOTICES.md",
                ),
                *runtime_licenses,
                (
                    PROJECT_ROOT / "src" / "agent_console" / "resources" / "default",
                    "lib/agent_console/resources/default",
                ),
            ],
            "includes": ["hid"],
            "packages": ["agent_console", "Foundation", "objc", "Quartz"],
            # Code objects otherwise retain this machine's checkout and Python
            # installation paths in co_filename.  Use stable virtual paths so
            # release archives do not disclose builder-specific directories.
            "replace_paths": [("*", "open-agent-deck-runtime")],
        }
    },
    executables=[
        Executable(
            PROJECT_ROOT / "scripts" / "agent_console_entry.py",
            target_name="agent-console",
        )
    ],
)
