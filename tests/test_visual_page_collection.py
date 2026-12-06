import json
from pathlib import Path
from types import SimpleNamespace

from PIL import Image
import pytest

from mddocx import visual_qa


@pytest.fixture
def renderer(monkeypatch):
    state = SimpleNamespace(pages=2, fail=False)
    monkeypatch.setattr(visual_qa.shutil, "which", lambda _name: "owned-mocked-tool")

    def convert(_docx, pdf, *_args):
        pdf.write_bytes(b"mocked PDF boundary")

    def rasterize(command, **_kwargs):
        if state.fail:
            return SimpleNamespace(returncode=1, stderr="controlled raster failure")
        prefix = Path(command[-1])
        for page in range(1, state.pages + 1):
            Image.new("RGB", (10, 10), "white").save(prefix.with_name(f"page-{page}.png"))
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(visual_qa, "_convert_to_pdf", convert)
    monkeypatch.setattr(visual_qa.subprocess, "run", rasterize)
    return state


def test_reused_render_directory_collects_current_pages_and_preserves_prior_files(
    tmp_path, renderer
):
    actual, baseline = tmp_path / "actual", tmp_path / "baseline"
    actual.mkdir()
    unrelated = actual / "page-99.png"
    unrelated.write_bytes(b"user-owned prior output")
    first = visual_qa.render_docx_pages(tmp_path / "unused.docx", actual)
    first_bytes = [path.read_bytes() for path in first]
    visual_qa.update_visual_baseline(actual, baseline)
    renderer.pages = 1
    second = visual_qa.render_docx_pages(tmp_path / "unused.docx", actual)
    assert len(first) == 2 and len(second) == 1
    assert first[0].parent != second[0].parent
    assert [path.read_bytes() for path in first] == first_bytes
    assert unrelated.read_bytes() == b"user-owned prior output"
    comparison = visual_qa.compare_visual_pages(baseline, actual)
    assert not comparison.ok and comparison.page_count == 1
    assert comparison.extra_baseline_pages == [2]
    baseline_unrelated = baseline / "page-123.png"
    baseline_unrelated.write_bytes(b"retained legacy baseline")
    visual_qa.update_visual_baseline(actual, baseline)
    assert visual_qa.compare_visual_pages(baseline, actual).ok
    assert baseline_unrelated.read_bytes() == b"retained legacy baseline"


@pytest.mark.parametrize("failure", ["empty", "raster_error", "copy_error"])
def test_failed_render_keeps_previous_manifest_and_pages(tmp_path, renderer, monkeypatch, failure):
    pages = visual_qa.render_docx_pages(tmp_path / "unused.docx", tmp_path / "pages")
    manifest = tmp_path / "pages" / ".mddocx-pages.json"
    before = manifest.read_bytes()
    images = [page.read_bytes() for page in pages]
    if failure == "empty":
        renderer.pages = 0
    elif failure == "raster_error":
        renderer.fail = True
    else:

        def fail_copy(*_args):
            raise OSError("controlled copy failure")

        monkeypatch.setattr(visual_qa.shutil, "copy2", fail_copy)
    with pytest.raises((visual_qa.VisualQAUnavailable, OSError)):
        visual_qa.render_docx_pages(tmp_path / "unused.docx", tmp_path / "pages")
    assert manifest.read_bytes() == before
    assert [page.read_bytes() for page in pages] == images


def test_empty_visual_inputs_cannot_pass_or_replace_previous_baseline(tmp_path, renderer):
    empty = tmp_path / "empty"
    empty.mkdir()
    empty_report = visual_qa.compare_visual_pages(empty, empty)
    assert not empty_report.ok and empty_report.min_similarity == 0
    baseline = tmp_path / "baseline"
    visual_qa.render_docx_pages(tmp_path / "unused.docx", baseline)
    before = (baseline / ".mddocx-pages.json").read_bytes()
    with pytest.raises(visual_qa.VisualQAUnavailable, match="No rendered page"):
        visual_qa.update_visual_baseline(empty, baseline)
    assert (baseline / ".mddocx-pages.json").read_bytes() == before


@pytest.mark.parametrize(
    "damage",
    ["missing", "empty_page", "empty_list", "escape", "absolute", "invalid_json", "duplicate"],
)
def test_invalid_current_manifest_cannot_fall_back_to_legacy_pages(tmp_path, damage):
    directory = tmp_path / "actual"
    directory.mkdir()
    legacy = directory / "page-1.png"
    Image.new("RGB", (10, 10), "white").save(legacy)
    outside = tmp_path / "page-2.png"
    Image.new("RGB", (10, 10), "white").save(outside)
    empty = directory / "page-3.png"
    empty.write_bytes(b"")
    values = {
        "missing": ["page-99.png"],
        "empty_page": [empty.name],
        "empty_list": [],
        "escape": ["../page-2.png"],
        "absolute": [str(outside)],
        "duplicate": [legacy.name, legacy.name],
    }
    manifest = directory / ".mddocx-pages.json"
    manifest.write_text(
        "{" if damage == "invalid_json" else json.dumps({"pages": values[damage]}), encoding="utf-8"
    )
    with pytest.raises(visual_qa.VisualQAUnavailable, match="manifest is invalid"):
        visual_qa.compare_visual_pages(directory, directory)
    assert legacy.is_file() and outside.is_file()


def test_baseline_update_with_relative_or_identical_directory_keeps_current_pages(
    tmp_path, renderer, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    visual_qa.render_docx_pages("unused.docx", "actual")
    first = visual_qa.update_visual_baseline("actual", "baseline")
    second = visual_qa.update_visual_baseline("baseline", "baseline")
    assert all(page.is_file() for page in [*first, *second])
    assert visual_qa.compare_visual_pages("actual", "baseline").ok
