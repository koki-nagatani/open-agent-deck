import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


@unittest.skipUnless(sys.platform == "darwin", "macOS installer test")
class MacOSBinaryInstallerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "artifact"
        self.install_parent = self.root / "application-support"
        self.cli_directory = self.root / "local-bin"
        self.script = (
            Path(__file__).parent.parent / "scripts" / "install-macos-binary.sh"
        )
        self._write_artifact("first")

    def _write_artifact(self, version: str) -> None:
        executable = self.source / "agent-console"
        executable.parent.mkdir(parents=True, exist_ok=True)
        executable.write_text(f"#!/bin/sh\necho {version}\n")
        executable.chmod(0o755)
        library = self.source / "lib"
        library.mkdir(exist_ok=True)
        (library / "resource.txt").write_text(version)

    def _run(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        environment = os.environ.copy()
        environment.update(
            {
                "HOME": str(self.root / "home"),
                "AGENT_DECK_INSTALL_PARENT": str(self.install_parent),
                "AGENT_DECK_CLI_DIRECTORY": str(self.cli_directory),
            }
        )
        return subprocess.run(
            [str(self.script), "--source", str(self.source), *arguments],
            check=False,
            capture_output=True,
            text=True,
            env=environment,
        )

    def test_installs_and_updates_runtime_through_stable_link(self) -> None:
        (self.source / ".DS_Store").write_text("finder")

        first = self._run()

        self.assertEqual(first.returncode, 0, first.stderr)
        runtime = self.install_parent / "bin" / "agent-console"
        cli = self.cli_directory / "agent-console"
        self.assertEqual(cli.readlink(), runtime)
        self.assertEqual(subprocess.check_output([cli], text=True).strip(), "first")
        self.assertFalse((self.install_parent / "bin" / ".DS_Store").exists())

        self._write_artifact("second")
        second = self._run()

        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(subprocess.check_output([cli], text=True).strip(), "second")
        self.assertFalse(
            any(self.install_parent.glob(".bin-previous.*")),
            "successful update must remove the previous runtime",
        )

    def test_requires_force_and_preserves_unrelated_cli_entry(self) -> None:
        self.cli_directory.mkdir()
        existing = self.cli_directory / "agent-console"
        existing.write_text("source install")

        rejected = self._run()

        self.assertEqual(rejected.returncode, 2)
        self.assertIn("--force-link", rejected.stderr)
        self.assertEqual(existing.read_text(), "source install")
        self.assertFalse((self.install_parent / "bin").exists())

        installed = self._run("--force-link")

        self.assertEqual(installed.returncode, 0, installed.stderr)
        self.assertTrue(existing.is_symlink())
        self.assertEqual(
            (self.cli_directory / "agent-console.before-standalone").read_text(),
            "source install",
        )

    def test_failed_link_install_restores_previous_runtime(self) -> None:
        installed = self._run()
        self.assertEqual(installed.returncode, 0, installed.stderr)
        cli = self.cli_directory / "agent-console"
        cli.unlink()
        self._write_artifact("second")
        self.cli_directory.chmod(0o500)
        self.addCleanup(self.cli_directory.chmod, 0o700)

        failed = self._run()

        self.assertNotEqual(failed.returncode, 0)
        runtime = self.install_parent / "bin" / "agent-console"
        self.assertEqual(subprocess.check_output([runtime], text=True).strip(), "first")

    def test_rejects_invalid_artifact_without_mutation(self) -> None:
        (self.source / "lib").rename(self.source / "missing-lib")

        result = self._run()

        self.assertEqual(result.returncode, 2)
        self.assertIn("invalid standalone artifact", result.stderr)
        self.assertFalse(self.install_parent.exists())


if __name__ == "__main__":
    unittest.main()
