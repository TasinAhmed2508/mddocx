"""Scoped provenance for local files consumed by a project build."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
from io import BufferedReader, RawIOBase, TextIOWrapper
from pathlib import Path

_active: ContextVar[InputVersions | None] = ContextVar("mddocx_input_versions", default=None)


class InputVersions:
    def __init__(self):
        self.versions: dict[Path, bytes | None] = {}
        self.changed: set[Path] = set()

    def __enter__(self):
        self._token = _active.set(self)
        return self

    def __exit__(self, *args):
        _active.reset(self._token)

    def record(self, path: Path, digest: bytes | None) -> None:
        path = path.resolve()
        previous = self.versions.setdefault(path, digest)
        if previous != digest:
            self.changed.add(path)


def tracking_inputs() -> bool:
    return _active.get() is not None


def record_input(path: Path, data: bytes | bytearray) -> None:
    current = _active.get()
    if current is not None:
        current.record(path, hashlib.sha256(data).digest())


def record_missing_input(path: Path) -> None:
    current = _active.get()
    if current is not None:
        current.record(path, None)


def file_version(path: Path) -> bytes | None:
    if not path.is_file():
        return None
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def read_input_bytes(path: Path, *, max_bytes: int | None = None) -> bytes:
    if max_bytes is None:
        data = path.read_bytes()
    else:
        buffer = bytearray()
        with path.open("rb") as stream:
            while len(buffer) <= max_bytes:
                chunk = stream.read(min(256 * 1024, max_bytes + 1 - len(buffer)))
                if not chunk:
                    break
                buffer.extend(chunk)
        data = bytes(buffer)
    if max_bytes is None or len(data) <= max_bytes:
        record_input(path, data)
    return data


def read_input_text(path: Path, *, encoding: str = "utf-8") -> str:
    text = read_input_bytes(path).decode(encoding)
    return text.replace("\r\n", "\n").replace("\r", "\n")


class _DigestReader(RawIOBase):
    def __init__(self, stream):
        self.stream = stream
        self.digest = hashlib.sha256()
        self.complete = False

    def readable(self):
        return True

    def readinto(self, buffer):
        count = self.stream.readinto(buffer)
        if count:
            self.digest.update(memoryview(buffer)[:count])
        else:
            self.complete = True
        return count


@contextmanager
def open_input_text(path: Path, *, encoding: str, newline: str | None = None):
    current = _active.get()
    if current is None:
        with path.open("r", encoding=encoding, newline=newline) as stream:
            yield stream
        return
    with path.open("rb", buffering=0) as raw:
        reader = _DigestReader(raw)
        with TextIOWrapper(BufferedReader(reader), encoding=encoding, newline=newline) as stream:
            yield stream
        if reader.complete:
            current.record(path, reader.digest.digest())
        else:
            current.changed.add(path.resolve())
