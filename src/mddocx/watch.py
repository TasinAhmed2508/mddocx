from __future__ import annotations

from pathlib import Path
from time import sleep
from typing import Callable

from .compiler import CompilationResult, Compiler
from .diagnostics import MddocxError
from .input_versions import InputVersions, file_version


def watch_file(
    source: Path,
    output: Path,
    *,
    interval: float,
    once: bool,
    on_build: Callable[[CompilationResult], None],
    on_error: Callable[[Exception], None],
) -> None:
    """Poll the source and local dependencies, rebuilding after a stable sample."""
    compiler = Compiler()
    dependencies = {source.resolve()}

    def snapshot():
        result = {}
        for path in dependencies:
            try:
                stat = path.stat()
                result[path] = (stat.st_mtime_ns, stat.st_size)
            except OSError:
                result[path] = None
        return result

    pending = None
    previous = snapshot()

    def track_dependencies(paths, consumed):
        nonlocal dependencies, previous
        new_dependencies = set(paths) - {output.resolve()}
        dependencies = {source.resolve(), *new_dependencies}
        current = snapshot()
        previous = {path: previous.get(path, value) for path, value in current.items()}
        for path, version in consumed.versions.items():
            if path not in dependencies:
                continue
            try:
                changed = path in consumed.changed or file_version(path) != version
            except OSError:
                continue
            if changed:
                # Content can change while its timestamp and size stay the same.
                previous[path] = (-1, -1)

    while True:
        try:
            with InputVersions() as consumed:
                result = compiler.compile_file(source, output)
        except (MddocxError, OSError, ValueError) as exc:
            if once:
                raise
            if compiler._dependencies:
                track_dependencies(compiler._dependencies, consumed)
            on_error(exc)
        else:
            track_dependencies(result.dependencies, consumed)
            on_build(result)
        if once:
            return
        while True:
            sleep(interval)
            current = snapshot()
            if current == previous:
                pending = None
            elif current == pending:
                previous, pending = current, None
                break
            else:
                pending = current
