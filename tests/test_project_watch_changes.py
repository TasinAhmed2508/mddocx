from docx import Document
import pytest

from mddocx import Compiler, load_project, watch_project
from mddocx.cli import main
import mddocx.project as project


class StopWatching(BaseException):
    pass


def _setup(root):
    chapters = root / "chapters"
    chapters.mkdir()
    source = chapters / "01.md"
    source.write_text("First chapter.", encoding="utf-8")
    manifest = root / "mddocx.yml"
    manifest.write_text("version: 1\nsources: ['chapters/*.md']\n", encoding="utf-8")
    return manifest, source, chapters / "02.md"


@pytest.mark.parametrize("during_build", [1, 2])
def test_watch_keeps_new_glob_sources_added_during_initial_or_later_build(
    tmp_path, monkeypatch, during_build
):
    manifest, source, new_source = _setup(tmp_path)
    render = Compiler._render
    renders = polls = 0
    events = []

    def render_then_add(*args, **kwargs):
        nonlocal renders
        result = render(*args, **kwargs)
        renders += 1
        if renders == during_build:
            new_source.write_text("New chapter.", encoding="utf-8")
        return result

    def poll(_):
        nonlocal polls
        polls += 1
        if during_build == 2 and polls == 1:
            source.write_text("Edited first chapter.", encoding="utf-8")
        assert polls <= 3, "Watcher missed the new chapter"

    def event(item):
        events.append(item.kind)
        if item.kind == "build":
            text = [p.text for p in Document(item.result.output_path).paragraphs]
            if "New chapter." in text:
                assert text[0] == (
                    "First chapter." if during_build == 1 else "Edited first chapter."
                )
                raise StopWatching

    monkeypatch.setattr(Compiler, "_render", render_then_add)
    monkeypatch.setattr(project.time, "sleep", poll)
    with pytest.raises(StopWatching):
        watch_project(manifest, on_event=event)
    assert renders == during_build + 1
    assert events == ["build"] + ["change", "build"] * during_build


def test_watch_keeps_edits_made_by_build_event_callback(tmp_path, monkeypatch):
    manifest, source, _ = _setup(tmp_path)
    events = []
    polls = 0

    def poll(_):
        nonlocal polls
        polls += 1
        assert polls <= 2, "Watcher discarded a source edit after the build"

    def event(item):
        events.append(item.kind)
        if item.kind == "build":
            text = [p.text for p in Document(item.result.output_path).paragraphs]
            if "Edited after build." in text:
                raise StopWatching
            source.write_text("Edited after build.", encoding="utf-8")

    monkeypatch.setattr(project.time, "sleep", poll)
    with pytest.raises(StopWatching):
        watch_project(manifest, on_event=event)
    assert events == ["build", "change", "build"]


def test_watch_initial_build_refreshes_glob_sources_before_baseline(tmp_path, monkeypatch):
    manifest, _, new_source = _setup(tmp_path)
    snapshot = project._watch_snapshot

    def add_before_snapshot(*args, **kwargs):
        new_source.write_text("New chapter.", encoding="utf-8")
        return snapshot(*args, **kwargs)

    def event(item):
        assert item.kind == "build"
        assert [p.text for p in Document(item.result.output_path).paragraphs] == [
            "First chapter.",
            "New chapter.",
        ]
        raise StopWatching

    monkeypatch.setattr(project, "_watch_snapshot", add_before_snapshot)
    with pytest.raises(StopWatching):
        watch_project(manifest, on_event=event)


@pytest.mark.parametrize("output_override", [None, "build/explicit.docx"])
def test_cli_watch_refreshes_glob_sources_before_initial_build(
    tmp_path, monkeypatch, output_override
):
    manifest, _, new_source = _setup(tmp_path)
    snapshot = project._watch_snapshot

    def add_before_snapshot(*args, **kwargs):
        new_source.write_text("New chapter.", encoding="utf-8")
        return snapshot(*args, **kwargs)

    monkeypatch.setattr(project, "_watch_snapshot", add_before_snapshot)
    args = ["watch", str(manifest), "--once", "--quiet"]
    if output_override:
        args += ["--output", output_override]
    assert main(args) == 0
    output = tmp_path / (output_override or "build/document.docx")
    assert [p.text for p in Document(output).paragraphs] == ["First chapter.", "New chapter."]


def test_watch_initial_build_keeps_explicit_manifest_values(tmp_path):
    manifest, source, _ = _setup(tmp_path)
    source.write_text("Value {{name}}.", encoding="utf-8")
    loaded = load_project(manifest)
    loaded.variables["name"] = "Caller value"

    def event(item):
        assert item.kind == "build"
        assert Document(item.result.output_path).paragraphs[0].text == "Value Caller value."
        raise StopWatching

    with pytest.raises(StopWatching):
        watch_project(loaded, on_event=event)


def test_watch_ignores_output_changed_before_initial_build(tmp_path, monkeypatch):
    manifest, _, _ = _setup(tmp_path)
    snapshot = project._watch_snapshot
    events = []
    polls = 0
    started = False

    def change_output_before_snapshot(*args, **kwargs):
        nonlocal started
        if not started:
            started = True
            with manifest.open("a", encoding="utf-8") as stream:
                stream.write("output: build/renamed.docx\n")
        return snapshot(*args, **kwargs)

    def poll(_):
        nonlocal polls
        polls += 1
        if polls == 3:
            raise StopWatching

    monkeypatch.setattr(project, "_watch_snapshot", change_output_before_snapshot)
    monkeypatch.setattr(project.time, "sleep", poll)
    with pytest.raises(StopWatching):
        watch_project(manifest, on_event=lambda item: events.append(item.kind))
    assert events == ["build"]
    assert (tmp_path / "build" / "renamed.docx").is_file()


@pytest.mark.parametrize("rename_output", [False, True])
def test_watch_ignores_generated_documents_and_cache_without_extra_rebuilds(
    tmp_path, monkeypatch, rename_output
):
    manifest, _, _ = _setup(tmp_path)
    events = []
    polls = 0

    def poll(_):
        nonlocal polls
        polls += 1
        if rename_output and polls == 1:
            with manifest.open("a", encoding="utf-8") as stream:
                stream.write("output: build/renamed.docx\n")
        if polls == 3:
            raise StopWatching

    monkeypatch.setattr(project.time, "sleep", poll)
    with pytest.raises(StopWatching):
        watch_project(manifest, on_event=lambda item: events.append(item.kind))
    assert events == (["build", "change", "build"] if rename_output else ["build"])
    assert (tmp_path / "build" / "document.docx").is_file()
    if rename_output:
        assert (tmp_path / "build" / "renamed.docx").is_file()


def test_watch_keeps_last_good_document_and_recovers_after_invalid_save(tmp_path, monkeypatch):
    manifest, source, _ = _setup(tmp_path)
    polls = 0
    events = []
    previous_output = None

    def poll(_):
        nonlocal polls
        polls += 1
        if polls == 1:
            source.write_text("---\ntitle: [broken\n---\n\nInvalid save.", encoding="utf-8")
        elif polls == 2:
            source.write_text("Repaired chapter.", encoding="utf-8")
        else:
            pytest.fail("Watcher did not recover after the source was repaired")

    def event(item):
        nonlocal previous_output
        events.append(item.kind)
        output = tmp_path / "build" / "document.docx"
        if item.kind == "error":
            assert output.read_bytes() == previous_output
        elif item.kind == "build":
            if previous_output is None:
                previous_output = output.read_bytes()
            else:
                assert Document(output).paragraphs[0].text == "Repaired chapter."
                raise StopWatching

    monkeypatch.setattr(project.time, "sleep", poll)
    with pytest.raises(StopWatching):
        watch_project(manifest, on_event=event)
    assert events == ["build", "change", "error", "change", "build"]
