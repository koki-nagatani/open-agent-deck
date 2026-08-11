import importlib.util
import marshal
import py_compile
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import CodeType

SCRIPT = (
    Path(__file__).resolve().parent.parent / "scripts" / "sanitize_frozen_bytecode.py"
)
SPEC = importlib.util.spec_from_file_location("sanitize_frozen_bytecode", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def code_filenames(code: CodeType) -> list[str]:
    filenames = [code.co_filename]
    for value in code.co_consts:
        if isinstance(value, CodeType):
            filenames.extend(code_filenames(value))
    return filenames


class SanitizeFrozenBytecodeTest(unittest.TestCase):
    def test_replaces_absolute_filenames_in_nested_code(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "private" / "example.py"
            source.parent.mkdir()
            source.write_text("def nested():\n    return 1\n", encoding="utf-8")
            bytecode = root / "example.pyc"
            py_compile.compile(str(source), cfile=str(bytecode), doraise=True)

            MODULE.sanitize_bytecode(bytecode)

            data = bytecode.read_bytes()
            code = marshal.loads(data[16:])
            self.assertEqual(
                code_filenames(code),
                [
                    "open-agent-deck-runtime/example.py",
                    "open-agent-deck-runtime/example.py",
                ],
            )
            self.assertNotIn(str(root), bytecode.read_text("latin-1"))

    def test_replaces_absolute_filenames_inside_library_archive(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "example.py"
            source.write_text("value = 1\n", encoding="utf-8")
            bytecode = root / "example.pyc"
            py_compile.compile(
                str(source),
                cfile=str(bytecode),
                dfile="/Volumes/private-build/example.py",
                doraise=True,
            )
            archive = root / "library.zip"
            with zipfile.ZipFile(archive, "w") as destination:
                destination.write(bytecode, "example.pyc")
            bytecode.unlink()

            MODULE.sanitize_archive(archive)

            with zipfile.ZipFile(archive) as result:
                code = marshal.loads(result.read("example.pyc")[16:])
            self.assertEqual(
                code.co_filename,
                "open-agent-deck-runtime/example.py",
            )


if __name__ == "__main__":
    unittest.main()
