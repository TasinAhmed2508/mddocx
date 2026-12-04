from io import BytesIO
import os
from zipfile import ZipFile

from docx import Document
from PIL import Image
import pytest

from mddocx import Compiler
from mddocx.diagnostics import MddocxError
from mddocx.input_versions import tracking_inputs
from mddocx.watch import watch_file


class StopWatching(BaseException):
    pass


def _setup(root, kind):
    source = root / "report.md"
    target = source
    body = "First document."
    updated = b"Later document."
    if kind == "image":
        target = root / "plot.png"
        Image.new("RGB", (8, 8), "blue").save(target)
        buffer = BytesIO()
        Image.new("RGB", (8, 8), "red").save(buffer, format="PNG")
        updated = buffer.getvalue()
        body = "![Plot](plot.png)"
    elif kind == "bibliography":
        target = root / "references.bib"
        target.write_text(
            "@book{r,title={First title},author={Doe, Jane},year={2024}}", encoding="utf-8"
        )
        updated = b"@book{r,title={Later title},author={Doe, Jane},year={2024}}"
        body = "---\nbibliography: references.bib\nauto_bibliography: true\n---\n\nText [@r]."
    elif kind == "csv":
        target = root / "values.csv"
        target.write_bytes(b"\xef\xbb\xbfName,Value\r\nA,1\r\n")
        updated = b"\xef\xbb\xbfName,Value\r\nA,2\r\n"
        body = "```data-table\nsource: values.csv\n```"
    source.write_text(body, encoding="utf-8")
    return source, target, updated


@pytest.mark.parametrize("kind", ["source", "image", "bibliography", "csv"])
@pytest.mark.parametrize("during_build", [1, 2])
def test_file_watch_rebuilds_consumed_inputs_changed_before_dependency_tracking(
    tmp_path, monkeypatch, kind, during_build
):
    source, target, updated = _setup(tmp_path, kind)
    output = source.with_suffix(".docx")
    compile_file = Compiler.compile_file
    builds = []
    renders = polls = 0

    def compile_then_change(*args, **kwargs):
        nonlocal renders
        result = compile_file(*args, **kwargs)
        renders += 1
        if renders == during_build:
            stat = target.stat()
            target.write_bytes(updated)
            os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        return result

    def on_build(result):
        builds.append(result.output_bytes)
        if len(builds) == during_build + 1:
            word = Document(BytesIO(result.output_bytes))
            if kind == "source":
                assert word.paragraphs[0].text == "Later document."
            elif kind == "bibliography":
                assert any("Later title" in p.text for p in word.paragraphs)
            elif kind == "csv":
                assert word.tables[0].cell(1, 1).text == "2"
            else:
                with ZipFile(BytesIO(result.output_bytes)) as package:
                    pictures = {
                        package.read(name)
                        for name in package.namelist()
                        if name.startswith("word/media/")
                    }
                assert pictures == {updated}
            assert output.read_bytes() == result.output_bytes
            raise StopWatching
        if during_build == 2 and len(builds) == 1:
            with source.open("a", encoding="utf-8") as stream:
                stream.write("\n\nTrigger another build.")

    def on_error(exc):
        pytest.fail(str(exc))

    def poll(_):
        nonlocal polls
        polls += 1
        assert polls <= 6, "Watcher missed the input change"

    monkeypatch.setattr(Compiler, "compile_file", compile_then_change)
    monkeypatch.setattr("mddocx.watch.sleep", poll)
    with pytest.raises(StopWatching):
        watch_file(source, output, interval=0.1, once=False, on_build=on_build, on_error=on_error)
    assert renders == during_build + 1
    assert builds[-1] != builds[during_build - 1]


@pytest.mark.parametrize("hash_failure", [False, True])
def test_unchanged_file_watch_dependencies_do_not_trigger_extra_builds(
    tmp_path, monkeypatch, hash_failure
):
    source, _, _ = _setup(tmp_path, "image")
    reference = Compiler().compile_file(source, tmp_path / "reference.docx").output_bytes
    builds = []
    polls = 0

    def poll(_):
        nonlocal polls
        polls += 1
        if polls == 3:
            raise StopWatching

    def on_error(exc):
        pytest.fail(str(exc))

    def denied(_):
        raise PermissionError("Input temporarily cannot be rechecked")

    monkeypatch.setattr("mddocx.watch.sleep", poll)
    if hash_failure:
        monkeypatch.setattr("mddocx.watch.file_version", denied)
    with pytest.raises(StopWatching):
        watch_file(
            source,
            source.with_suffix(".docx"),
            interval=0.1,
            once=False,
            on_build=lambda result: builds.append(result.output_bytes),
            on_error=on_error,
        )
    assert len(builds) == 1
    assert builds[0] == reference


@pytest.mark.parametrize("invalid", [False, True])
def test_file_watch_once_does_not_poll_or_leak_input_tracking(tmp_path, monkeypatch, invalid):
    source, _, _ = _setup(tmp_path, "image")
    output = source.with_suffix(".docx")
    output.write_bytes(b"previous output")
    if invalid:
        source.write_text("---\ntitle: [\n---\nBroken source.", encoding="utf-8")
    builds = []

    def on_build(result):
        assert not tracking_inputs()
        builds.append(result.output_bytes)

    def unexpected(*args):
        pytest.fail("Watch once must return or propagate its conversion error")

    monkeypatch.setattr("mddocx.watch.sleep", unexpected)
    if invalid:
        with pytest.raises(MddocxError, match="PARSE353"):
            watch_file(
                source, output, interval=0.1, once=True, on_build=on_build, on_error=unexpected
            )
        assert output.read_bytes() == b"previous output"
        assert not builds
    else:
        watch_file(source, output, interval=0.1, once=True, on_build=on_build, on_error=unexpected)
        assert builds == [output.read_bytes()]
    assert not tracking_inputs()
