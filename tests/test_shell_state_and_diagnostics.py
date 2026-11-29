from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from threading import Barrier

from docx import Document
import pytest
import yaml

from mddocx.interactive import history
from mddocx.interactive.history import ShellPreferences
from mddocx.interactive.shell import InteractiveConsole
import mddocx.project as project


def _save(kind, root, changed=False):
    if kind == "preferences":
        history.save_shell_preferences(ShellPreferences(True, not changed))
        return history.preferences_path()
    stem = "second" if changed else "first"
    history.add_recent(
        source=root / f"{stem}.md",
        output=root / f"{stem}.docx",
        action="render",
        workspace=root,
        settings={"theme": "report", "label": "বাংলা"},
    )
    return history.recent_path()


@pytest.mark.parametrize("kind", ["preferences", "recent"])
def test_shell_state_keeps_another_pending_writer_file(tmp_path, monkeypatch, kind):
    monkeypatch.setattr(history, "state_directory", lambda: tmp_path / "state")
    target = _save(kind, tmp_path)
    other_pending = target.with_suffix(".tmp")
    other_pending.write_bytes(b"another session's pending write")
    _save(kind, tmp_path, changed=True)
    assert other_pending.read_bytes() == b"another session's pending write"
    payload = json.loads(target.read_text(encoding="utf-8"))
    if kind == "preferences":
        assert payload == {"initialized": True, "allow_remote_resources": False}
    else:
        assert [Path(item["source"]).stem for item in payload] == ["second", "first"]
        assert payload[0]["settings"]["label"] == "বাংলা"
    assert set(target.parent.iterdir()) == {target, other_pending}


@pytest.mark.parametrize("kind", ["preferences", "recent"])
def test_failed_shell_state_replace_preserves_previous_state_and_cleans_owned_temp(
    tmp_path, monkeypatch, kind
):
    monkeypatch.setattr(history, "state_directory", lambda: tmp_path / "state")
    target = _save(kind, tmp_path)
    original = target.read_bytes()
    replace = Path.replace

    def denied(path, destination):
        if destination == target:
            raise PermissionError("State file is locked")
        return replace(path, destination)

    monkeypatch.setattr(Path, "replace", denied)
    _save(kind, tmp_path, changed=True)
    assert target.read_bytes() == original
    assert set(target.parent.iterdir()) == {target}


def test_concurrent_preferences_publish_from_independent_complete_snapshots(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "state_directory", lambda: tmp_path / "state")
    barrier = Barrier(2)
    replace = Path.replace
    pending = []

    def publish(path, target):
        pending.append((path, json.loads(path.read_text(encoding="utf-8"))))
        barrier.wait(timeout=10)
        return replace(path, target)

    monkeypatch.setattr(Path, "replace", publish)
    with ThreadPoolExecutor(max_workers=2) as executor:
        list(
            executor.map(
                history.save_shell_preferences,
                [ShellPreferences(True, True), ShellPreferences(True, False)],
            )
        )
    assert len({path for path, _ in pending}) == 2
    assert {item["allow_remote_resources"] for _, item in pending} == {True, False}
    assert history.load_shell_preferences().initialized
    assert set(history.state_directory().iterdir()) == {history.preferences_path()}


def test_recent_history_skips_missing_or_invalid_document_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "state_directory", lambda: tmp_path)
    valid = {"source": str(tmp_path / "source.md"), "output": str(tmp_path / "output.docx")}
    history.recent_path().write_text(
        json.dumps(
            [
                {},
                {"source": "x.md", "output": None},
                {"source": [], "output": "x.docx"},
                {"source": "x.md", "output": "   "},
                valid,
            ]
        ),
        encoding="utf-8",
    )
    (entry,) = history.load_recent()
    assert entry.source == valid["source"] and entry.output == valid["output"]


def test_shell_does_not_discover_a_directory_as_the_last_document(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "state_directory", lambda: tmp_path)
    history.recent_path().write_text(
        json.dumps([{}, {"source": "source.md", "output": str(tmp_path)}]), encoding="utf-8"
    )
    shell = InteractiveConsole(tmp_path, writer=lambda _: None)
    assert shell.last_output is None


def test_shell_skips_unreadable_recent_outputs(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "state_directory", lambda: tmp_path)
    blocked, valid = tmp_path / "blocked.docx", tmp_path / "valid.docx"
    Document().save(valid)
    history.recent_path().write_text(
        json.dumps(
            [{"source": "a.md", "output": str(blocked)}, {"source": "b.md", "output": str(valid)}]
        ),
        encoding="utf-8",
    )
    is_file = Path.is_file

    def denied(path):
        if path == blocked:
            raise PermissionError("Recent output is unavailable")
        return is_file(path)

    monkeypatch.setattr(Path, "is_file", denied)
    shell = InteractiveConsole(tmp_path, writer=lambda _: None)
    assert shell.last_output == valid


def _project(root):
    source = root / "report.md"
    source.write_text("# Report\n\nBody.", encoding="utf-8")
    manifest = root / "mddocx.yml"
    manifest.write_text(
        "version: 1\nsources: [report.md]\nvariables:\n  name: Example\nrender:\n  theme: report\n",
        encoding="utf-8",
    )
    return source, manifest


def test_shell_config_update_preserves_unicode_and_other_project_values(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "state_directory", lambda: tmp_path / "state")
    source, manifest = _project(tmp_path)
    original_source = source.read_bytes()
    shell = InteractiveConsole(tmp_path, writer=lambda _: None)
    assert shell.execute_line('config set render.title "বাংলা প্রতিবেদন"').exit_code == 0
    result = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    assert result["render"] == {"theme": "report", "title": "বাংলা প্রতিবেদন"}
    assert result["sources"] == ["report.md"]
    assert result["variables"] == {"name": "Example"}
    assert source.read_bytes() == original_source
    assert not list(tmp_path.glob(".mddocx-*.tmp"))


def test_shell_config_replace_failure_preserves_previous_manifest(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "state_directory", lambda: tmp_path / "state")
    source, manifest = _project(tmp_path)
    original_manifest, original_source = manifest.read_bytes(), source.read_bytes()
    messages = []
    shell = InteractiveConsole(tmp_path, writer=messages.append)
    replace = Path.replace

    def denied(path, destination):
        if destination == manifest:
            raise PermissionError("Manifest is locked")
        return replace(path, destination)

    monkeypatch.setattr(Path, "replace", denied)
    assert shell.execute_line("config set render.title Updated").exit_code == 2
    assert any("Manifest is locked" in line for line in messages)
    assert manifest.read_bytes() == original_manifest
    assert source.read_bytes() == original_source
    assert not list(tmp_path.glob(".mddocx-*.tmp"))


@pytest.mark.parametrize(
    "text,code",
    [
        ("version: [broken\n", "PROJECT810"),
        ("[entry]\n", "PROJECT811"),
        ("false\n", "PROJECT811"),
        ("0\n", "PROJECT811"),
    ],
)
def test_shell_config_rejects_invalid_yaml_without_replacing_it(tmp_path, monkeypatch, text, code):
    monkeypatch.setattr(history, "state_directory", lambda: tmp_path / "state")
    _, manifest = _project(tmp_path)
    manifest.write_text(text, encoding="utf-8")
    original = manifest.read_bytes()
    messages = []
    shell = InteractiveConsole(tmp_path, writer=messages.append)
    assert shell.execute_line("config set render.title Updated").exit_code == 2
    assert manifest.read_bytes() == original
    assert any(code in line for line in messages)
    (diagnostic,) = shell.last_diagnostics
    assert diagnostic["source_file"] == str(manifest)
    if code == "PROJECT810":
        assert diagnostic["line"] >= 1


def test_shell_config_overview_reports_invalid_render_mapping(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "state_directory", lambda: tmp_path / "state")
    _, manifest = _project(tmp_path)
    manifest.write_text("version: 1\nsources: [report.md]\nrender: [bad]\n", encoding="utf-8")
    messages = []
    shell = InteractiveConsole(tmp_path, writer=messages.append)
    assert shell.execute_line("config").exit_code == 2
    assert any("PROJECT821" in line for line in messages)


def test_shell_check_reports_and_clears_source_warnings(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "state_directory", lambda: tmp_path / "state")
    source = tmp_path / "report.md"
    source.write_text("# Report\n\n\\[\nx^2", encoding="utf-8")
    messages = []
    shell = InteractiveConsole(tmp_path, writer=messages.append)
    assert shell.cmd_check([str(source)]) == 0
    assert any("MATH101" in line for line in messages)
    diagnostic = next(item for item in shell.last_diagnostics if item["code"] == "MATH101")
    assert diagnostic["source_file"] == str(source)
    assert diagnostic["line"] == 3
    source.write_text("# Corrected\n\nBody.", encoding="utf-8")
    assert shell.cmd_check([str(source)]) == 0
    assert shell.last_diagnostics == []


@pytest.mark.parametrize("command", ["build", "watch"])
def test_shell_project_commands_show_cache_write_warnings(tmp_path, monkeypatch, command):
    monkeypatch.setattr(history, "state_directory", lambda: tmp_path / "state")
    _, manifest = _project(tmp_path)
    messages = []
    shell = InteractiveConsole(tmp_path, writer=messages.append)

    def denied(*args):
        raise PermissionError("Cache is locked")

    monkeypatch.setattr(project, "atomic_write_bytes", denied)
    args = [str(manifest)] + (["--once"] if command == "watch" else [])
    assert getattr(shell, "cmd_" + command)(args) == 0
    assert any("CACHE403" in line for line in messages)
    assert any(item["code"] == "CACHE403" for item in shell.last_diagnostics)
    assert Document(shell.last_output).paragraphs[0].text == "Report"


def test_shell_watch_refreshes_sources_created_during_startup(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "state_directory", lambda: tmp_path / "state")
    _, manifest = _project(tmp_path)
    manifest.write_text("version: 1\nsources: ['*.md']\n", encoding="utf-8")
    snapshot = project._watch_snapshot

    def add_before_snapshot(*args, **kwargs):
        (tmp_path / "second.md").write_text("New chapter.", encoding="utf-8")
        return snapshot(*args, **kwargs)

    shell = InteractiveConsole(tmp_path, writer=lambda _: None)
    monkeypatch.setattr(project, "_watch_snapshot", add_before_snapshot)
    assert shell.cmd_watch([str(manifest), "--once"]) == 0
    assert "New chapter." in [p.text for p in Document(shell.last_output).paragraphs]


def test_shell_render_succeeds_when_recent_history_cannot_be_replaced(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "state_directory", lambda: tmp_path / "state")
    source = tmp_path / "report.md"
    source.write_text("# Report\n\nBody.", encoding="utf-8")
    shell = InteractiveConsole(tmp_path, writer=lambda _: None)
    replace = Path.replace

    def denied(path, destination):
        if destination == history.recent_path():
            raise PermissionError("Recent history is locked")
        return replace(path, destination)

    monkeypatch.setattr(Path, "replace", denied)
    assert shell.cmd_render([str(source)]) == 0
    assert Document(shell.last_output).paragraphs[0].text == "Report"
    assert not list(history.state_directory().glob(".mddocx-*.tmp"))
