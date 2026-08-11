import marshal
import os
import sys
import tempfile
import zipfile
from pathlib import Path, PureWindowsPath
from types import CodeType

VIRTUAL_ROOT = Path("open-agent-deck-runtime")


def sanitized_code(code: CodeType) -> CodeType:
    constants = tuple(
        sanitized_code(value) if isinstance(value, CodeType) else value
        for value in code.co_consts
    )
    filename = Path(code.co_filename)
    if filename.is_absolute():
        filename = VIRTUAL_ROOT / filename.name
    return code.replace(co_consts=constants, co_filename=str(filename))


def sanitized_bytecode(data: bytes, source: str) -> bytes:
    if len(data) < 16:
        raise ValueError(f"invalid Python bytecode header: {source}")
    code = marshal.loads(data[16:])
    if not isinstance(code, CodeType):
        raise ValueError(f"bytecode does not contain a code object: {source}")
    sanitized = sanitized_code(code)
    validate_code(sanitized, source)
    return data[:16] + marshal.dumps(sanitized)


def validate_code(code: CodeType, source: str) -> None:
    filename = code.co_filename
    if Path(filename).is_absolute() or PureWindowsPath(filename).is_absolute():
        raise ValueError(f"bytecode contains an absolute source path: {source}")
    for value in code.co_consts:
        if isinstance(value, CodeType):
            validate_code(value, source)


def sanitize_bytecode(path: Path) -> None:
    path.write_bytes(sanitized_bytecode(path.read_bytes(), str(path)))


def sanitize_archive(path: Path) -> None:
    temporary_descriptor, temporary_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}."
    )
    os.close(temporary_descriptor)
    temporary = Path(temporary_name)
    try:
        with zipfile.ZipFile(path) as source, zipfile.ZipFile(temporary, "w") as target:
            for entry in source.infolist():
                data = source.read(entry)
                if entry.filename.endswith(".pyc"):
                    data = sanitized_bytecode(data, f"{path}:{entry.filename}")
                target.writestr(entry, data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def main(arguments: list[str]) -> int:
    if len(arguments) != 1:
        raise ValueError("usage: sanitize_frozen_bytecode.py ARTIFACT_DIRECTORY")
    root = Path(arguments[0])
    for path in root.rglob("*.pyc"):
        sanitize_bytecode(path)
    for path in root.rglob("*.zip"):
        sanitize_archive(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
