from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import os
import tracemalloc
from zipfile import ZipFile

from docx import Document
from PIL import Image
import pytest

from mddocx import Compiler, RenderConfig, build_project, load_project, watch_project
from mddocx.diagnostics import MddocxError


def test_small_resource_snapshot_does_not_allocate_the_entire_resource_budget(tmp_path):
    from mddocx.input_versions import InputVersions, read_input_bytes

    image = tmp_path / "image.png"
    image.write_bytes(b"x" * 1024)
    with InputVersions() as versions:
        tracemalloc.start()
        try:
            assert read_input_bytes(image, max_bytes=10_000_000) == image.read_bytes()
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
    assert peak < 1_000_000
    assert image in versions.versions


def test_growing_resource_read_stays_bounded_and_is_not_certified(tmp_path):
    from mddocx.input_versions import InputVersions, read_input_bytes

    image = tmp_path / "image.png"
    image.write_bytes(b"x" * 1024)
    with InputVersions() as versions:
        assert len(read_input_bytes(image, max_bytes=100)) == 101
    assert image not in versions.versions


def _setup(root, kind):
    root.mkdir(exist_ok=True)
    source = root / "main.md"
    manifest = root / "mddocx.yml"
    body, render, config = "# Report\n\nBody.", "", None
    target = source
    updated = b"# Report\n\nChanged."
    if kind == "template":
        target = root / "company.docx"
        word = Document()
        word.sections[0].header.paragraphs[0].text = "First header"
        word.save(target)
        word.sections[0].header.paragraphs[0].text = "Second header"
        buffer = BytesIO()
        word.save(buffer)
        updated = buffer.getvalue()
        render = "render:\n  template: company.docx\n"
    elif kind == "include":
        body = "@include chapter.md\n"
        target = root / "chapter.md"
        target.write_text("First chapter.", encoding="utf-8")
        updated = b"Second chapter."
    elif kind in {"csv", "json"}:
        target = root / ("values." + kind)
        if kind == "csv":
            target.write_bytes(b"\xef\xbb\xbfName,Value\r\nA,1\r\n")
            updated = b"\xef\xbb\xbfName,Value\r\nA,2\r\n"
        else:
            target.write_text('[{"Name":"A","Value":1}]', encoding="utf-8")
            updated = b'[{"Name":"A","Value":2}]'
        body += f"\n\n```data-table\nsource: {target.name}\n```"
    elif kind in {"bib", "csl"}:
        target = root / "references.bib"
        target.write_text(
            "@book{r,title={First title},author={Doe, Jane},year={2024}}", encoding="utf-8"
        )
        updated = b"@book{r,title={Second title},author={Doe, Jane},year={2024}}"
        body += "\n\nCitation [@r]."
        render = "render:\n  bibliography: references.bib\n  auto_bibliography: true\n"
        if kind == "csl":
            target = root / "style.csl"
            style = (
                '<style xmlns="http://purl.org/net/xbiblio/csl" version="1.0" class="in-text">'
                "<info><title>Style</title><id>https://example.test/style</id><updated>2026-01-01T00:00:00+00:00</updated></info>"
                '<citation><layout prefix="FIRST"><text variable="title"/></layout></citation>'
                '<bibliography><layout><text variable="title"/></layout></bibliography></style>'
            )
            target.write_text(style, encoding="utf-8")
            updated = style.replace("FIRST", "SECOND").encode()
            config = RenderConfig()
            config.citations.style_file = target
    elif kind == "image":
        target = root / "plot.png"
        Image.new("RGB", (8, 8), "blue").save(target)
        buffer = BytesIO()
        Image.new("RGB", (8, 8), "red").save(buffer, format="PNG")
        updated = buffer.getvalue()
        body += "\n\n![Plot](plot.png)"
    elif kind == "manifest":
        body = "Value {{name}}."
        render = "variables:\n  name: First\n"
        target = manifest
        updated = b"version: 1\nsources: [main.md]\nvariables:\n  name: Second\n"
    source.write_text(body, encoding="utf-8")
    manifest.write_text("version: 1\nsources: [main.md]\n" + render, encoding="utf-8")
    return manifest, target, updated, config


@pytest.mark.parametrize(
    "kind", ["source", "include", "template", "csv", "json", "bib", "csl", "image", "manifest"]
)
def test_changed_consumed_input_preserves_previous_document_and_cache(tmp_path, monkeypatch, kind):
    manifest, target, updated, config = _setup(tmp_path, kind)
    first = build_project(manifest, config=config)
    original = first.output_path.read_bytes()
    state = tmp_path / ".mddocx" / "build-state.json"
    original_state = state.read_bytes() if state.exists() else None
    render = Compiler._render

    def render_then_change(*args, **kwargs):
        result = render(*args, **kwargs)
        target.write_bytes(updated)
        return result

    with monkeypatch.context() as active:
        active.setattr(Compiler, "_render", render_then_change)
        with pytest.raises(MddocxError, match="PROJECT830") as failed:
            build_project(manifest, config=config, force=True)
    assert failed.value.diagnostic.source_file == str(target.resolve())
    assert first.output_path.read_bytes() == original
    assert (state.read_bytes() if state.exists() else None) == original_state
    stable = build_project(manifest, config=config)
    assert stable.built and stable.output_path.read_bytes() != original
    if config is None:
        assert build_project(manifest).skipped


def test_template_change_after_validation_is_rejected_before_first_publication(
    tmp_path, monkeypatch
):
    import mddocx.templates as templates

    manifest, template, _, _ = _setup(tmp_path, "template")
    validate = templates.validated_docx_parts

    def validate_then_change(blob, config):
        roots = validate(blob, config)
        template.write_bytes(b"changed after validation")
        return roots

    monkeypatch.setattr(templates, "validated_docx_parts", validate_then_change)
    with pytest.raises(MddocxError, match="PROJECT830"):
        build_project(manifest)
    assert not (tmp_path / "build" / "document.docx").exists()
    assert not (tmp_path / ".mddocx" / "build-state.json").exists()


def test_repeated_include_cannot_cache_mixed_versions_even_when_file_is_restored(
    tmp_path, monkeypatch
):
    import mddocx.project as project

    manifest, chapter, _, _ = _setup(tmp_path, "include")
    (tmp_path / "main.md").write_text("@include chapter.md\n@include chapter.md", encoding="utf-8")
    first = build_project(manifest)
    original_output = first.output_path.read_bytes()
    original_chapter = chapter.read_bytes()
    acquire = project.acquire_markdown_source
    reads = 0

    def acquire_changed(path, limit):
        nonlocal reads
        result = acquire(path, limit)
        if path == chapter:
            reads += 1
            chapter.write_bytes(b"Changed chapter." if reads == 1 else original_chapter)
        return result

    with monkeypatch.context() as active:
        active.setattr(project, "acquire_markdown_source", acquire_changed)
        with pytest.raises(MddocxError, match="PROJECT830"):
            build_project(manifest, force=True)
    assert first.output_path.read_bytes() == original_output
    assert build_project(manifest).skipped


def test_live_manifest_values_participate_in_cache_key(tmp_path):
    manifest, _, _, _ = _setup(tmp_path, "manifest")
    loaded = load_project(manifest)
    build_project(loaded)
    assert build_project(loaded).skipped
    loaded.variables["name"] = "Caller value"
    changed = build_project(loaded)
    assert changed.built
    assert "Value Caller value." in [p.text for p in Document(changed.output_path).paragraphs]
    assert build_project(loaded).skipped
    assert build_project(manifest).built


def test_recursive_metadata_retains_limit_diagnostic_and_previous_output(tmp_path):
    manifest, _, _, _ = _setup(tmp_path, "source")
    first = build_project(manifest)
    previous_output = first.output_path.read_bytes()
    state = tmp_path / ".mddocx" / "build-state.json"
    previous_state = state.read_bytes()
    with manifest.open("a", encoding="utf-8") as stream:
        stream.write("metadata:\n  custom: &cycle\n    self: *cycle\n")
    with pytest.raises(MddocxError, match="LIMIT403"):
        build_project(manifest)
    assert first.output_path.read_bytes() == previous_output
    assert state.read_bytes() == previous_state


def test_missing_optional_input_is_tracked_and_creation_invalidates_cache(tmp_path):
    manifest, _, _, _ = _setup(tmp_path, "bib")
    bibliography = tmp_path / "references.bib"
    bibliography.unlink()
    first = build_project(manifest)
    assert bibliography in first.dependencies
    assert build_project(manifest).skipped
    bibliography.write_text("@book{r,title={Now available}}", encoding="utf-8")
    assert build_project(manifest).built


def test_cached_diagnostics_are_retained_and_corrupt_records_rebuild(tmp_path):
    manifest, _, _, _ = _setup(tmp_path, "bib")
    (tmp_path / "references.bib").unlink()
    first = build_project(manifest)
    assert first.diagnostics
    cached = build_project(manifest)
    assert cached.skipped and cached.diagnostics == first.diagnostics
    state_path = tmp_path / ".mddocx" / "build-state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["diagnostics"] = [{"severity": "invalid", "code": "CITE201", "message": "bad"}]
    state_path.write_text(json.dumps(state), encoding="utf-8")
    rebuilt = build_project(manifest)
    assert rebuilt.built and rebuilt.diagnostics == first.diagnostics
    assert build_project(manifest).skipped


def test_cache_checks_inputs_after_hashing_existing_output(tmp_path, monkeypatch):
    import mddocx.project as project

    manifest, source, updated, _ = _setup(tmp_path, "source")
    first = build_project(manifest)
    digest = project.hashlib.file_digest
    changed = False

    def digest_then_change(stream, algorithm):
        nonlocal changed
        value = digest(stream, algorithm)
        if not changed and stream.name == str(first.output_path):
            changed = True
            source.write_bytes(updated)
        return value

    with monkeypatch.context() as active:
        active.setattr(project.hashlib, "file_digest", digest_then_change)
        result = build_project(manifest)
    assert changed and result.built
    assert "Changed." in [p.text for p in Document(result.output_path).paragraphs]
    assert build_project(manifest).skipped


def test_cache_write_failure_keeps_written_document_and_previous_cache(tmp_path, monkeypatch):
    import mddocx.project as project

    manifest, source, updated, _ = _setup(tmp_path, "source")
    first = build_project(manifest)
    state = tmp_path / ".mddocx" / "build-state.json"
    old_state = state.read_bytes()
    source.write_bytes(updated)

    def denied(*args, **kwargs):
        raise PermissionError("Cache is locked")

    with monkeypatch.context() as active:
        active.setattr(project, "atomic_write_bytes", denied)
        result = build_project(manifest)
    assert result.built and any(d.code == "CACHE403" for d in result.diagnostics)
    assert "Changed." in [p.text for p in Document(first.output_path).paragraphs]
    assert state.read_bytes() == old_state
    assert build_project(manifest).built
    assert build_project(manifest).skipped


def test_watch_retries_input_race_without_another_metadata_change(tmp_path, monkeypatch):
    import mddocx.project as project

    manifest, source, _, _ = _setup(tmp_path, "source")
    first = build_project(manifest)
    previous_output = first.output_path.read_bytes()
    source.write_text("First.", encoding="utf-8")
    render = Compiler._render
    changed = False
    events = []

    def render_then_change(*args, **kwargs):
        nonlocal changed
        result = render(*args, **kwargs)
        if not changed:
            changed = True
            stat = source.stat()
            source.write_text("Later.", encoding="utf-8")
            os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        return result

    def event(item):
        events.append(item.kind)
        if item.kind == "error":
            assert "PROJECT830" in item.error
            assert first.output_path.read_bytes() == previous_output
        elif item.kind == "build":
            assert "Later." in [p.text for p in Document(item.result.output_path).paragraphs]
            raise KeyboardInterrupt

    monkeypatch.setattr(Compiler, "_render", render_then_change)
    monkeypatch.setattr(project.time, "sleep", lambda _: None)
    with pytest.raises(KeyboardInterrupt):
        watch_project(manifest, on_event=event)
    assert events == ["error", "change", "build"]
    assert build_project(manifest).skipped


def test_parallel_project_builds_do_not_share_input_versions(tmp_path):
    manifests = [_setup(tmp_path / name, "source")[0] for name in ("first", "second")]
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(build_project, manifests))
    for result, manifest in zip(results, manifests, strict=True):
        assert all(path.is_relative_to(manifest.parent) for path in result.dependencies)
        assert build_project(manifest).skipped


def test_local_image_snapshots_preserve_picture_names_and_distinct_image_bytes(tmp_path):
    from lxml import etree

    manifest, first_image, _, _ = _setup(tmp_path, "image")
    second_image = tmp_path / "other" / first_image.name
    second_image.parent.mkdir()
    Image.new("RGB", (8, 8), "red").save(second_image)
    (tmp_path / "main.md").write_text(
        "![First](plot.png)\n\n![Second](other/plot.png)", encoding="utf-8"
    )
    result = build_project(manifest)
    with ZipFile(result.output_path) as package:
        document = etree.fromstring(package.read("word/document.xml"))
        names = document.xpath(
            "//pic:cNvPr/@name",
            namespaces={"pic": "http://schemas.openxmlformats.org/drawingml/2006/picture"},
        )
        assert names == ["plot.png", "plot.png"]
        pictures = {
            package.read(name) for name in package.namelist() if name.startswith("word/media/")
        }
    assert pictures == {first_image.read_bytes(), second_image.read_bytes()}
    assert {first_image, second_image}.issubset(result.dependencies)
    assert build_project(manifest).skipped


@pytest.mark.parametrize(
    "engine", ["mddocx-project-v29", "mddocx-project-v41", "mddocx-project-v42"]
)
def test_legacy_cache_engine_is_rebuilt_once(tmp_path, monkeypatch, engine):
    import mddocx.project as project

    manifest, _, _, _ = _setup(tmp_path, "source")
    with monkeypatch.context() as legacy:
        legacy.setattr(project, "_PROJECT_ENGINE_VERSION", engine)
        first = build_project(manifest)
        assert build_project(manifest).skipped
    updated = build_project(manifest)
    assert updated.built and updated.fingerprint != first.fingerprint
    assert build_project(manifest).skipped
