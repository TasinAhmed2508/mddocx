from io import BytesIO

from docx import Document
from docx.enum.section import WD_SECTION
from docx.oxml.ns import qn
from docx.shared import Mm
from PIL import Image
import pytest

from mddocx import Compiler, RenderConfig, render_many
from mddocx.ooxml.fields import add_bookmark, add_hyperlink, add_ref_field
from mddocx.render.renderer import DocxRenderer
from mddocx.validation import validated_docx_parts


@pytest.mark.parametrize("kind", ["header", "footer"])
@pytest.mark.parametrize("initial_sections", [1, 2])
@pytest.mark.parametrize("variant", ["default", "first_page", "even_page"])
def test_story_overrides_preserve_secondary_content_and_bindings_in_every_section(
    tmp_path, kind, initial_sections, variant
):
    image = tmp_path / "logo.png"
    Image.new("RGB", (12, 8), "blue").save(image)
    template = Document()
    surface = kind if variant == "default" else f"{variant}_{kind}"
    story = getattr(template.sections[0], surface)
    story.paragraphs[0].text = "Old title"
    add_bookmark(story.paragraphs[0], "anchor", 50)
    extra = story.add_paragraph("Preserved legal notice ")
    add_hyperlink(extra, "Policy", "https://example.org/policy")
    extra.add_run().add_picture(str(image), width=Mm(8))
    add_bookmark(extra, "notice", 60)
    table = story.add_table(1, 1, Mm(60))
    table.cell(0, 0).text = "Company detail"
    if initial_sections == 2:
        template.add_section(WD_SECTION.CONTINUOUS)
    path = tmp_path / "company.docx"
    template.save(path)
    original = path.read_bytes()
    config = RenderConfig(template=path)
    settings = getattr(config, kind)
    if variant == "default":
        settings.text = "New title {PAGE}"
    else:
        setattr(
            settings,
            "different_first_page" if variant == "first_page" else "different_odd_even",
            True,
        )
        setattr(settings, f"{variant}_text", "New title {PAGE}")
    source = tmp_path / "main.md"
    source.write_text(
        "# First\n\n<!-- sectionbreak orientation=landscape -->\n\n# notice_2\n\nText.",
        encoding="utf-8",
    )
    result = Compiler(config).compile_file(source, source.with_suffix(".docx"))
    actual = Document(BytesIO(result.output_bytes))
    assert len(actual.sections) == initial_sections + 1
    roots = validated_docx_parts(result.output_bytes, config.validation)
    bookmarks = [
        node.get(qn("w:name"))
        for root in roots.values()
        for node in root.iter(qn("w:bookmarkStart"))
    ]
    assert len(bookmarks) == len(set(bookmarks))
    for section in actual.sections:
        copied = getattr(section, surface)
        assert copied.paragraphs[0].text == "New title 1"
        assert copied.paragraphs[1].text == "Preserved legal notice Policy"
        assert copied.paragraphs[1].hyperlinks[0].url == "https://example.org/policy"
        assert copied.tables[0].cell(0, 0).text == "Company detail"
        (picture,) = list(copied._element.iter(qn("a:blip")))
        assert copied.part.related_parts[picture.get(qn("r:embed"))].blob == image.read_bytes()
    assert path.read_bytes() == original
    verified = Compiler(config).verify(source, result.output_bytes)
    assert verified.ok, verified.to_json()


def test_reused_renderer_resets_template_bookmark_allocations(tmp_path):
    template = Document()
    paragraph = template.sections[0].header.paragraphs[0]
    paragraph.text = "Original"
    add_bookmark(paragraph, "report", 10)
    template.add_section(WD_SECTION.CONTINUOUS)
    path = tmp_path / "company.docx"
    template.save(path)
    config = RenderConfig(template=path)
    config.header.text = "New text"
    compiler = Compiler(config)
    document = compiler.normalize(
        compiler.parse_string("# report\n\n[report](#report)").document
    ).document
    renderer = DocxRenderer()
    names = []
    for _ in range(2):
        blob = renderer.render(document, config)
        roots = validated_docx_parts(blob, config.validation)
        names.append(
            [
                node.get(qn("w:name"))
                for root in roots.values()
                for node in root.iter(qn("w:bookmarkStart"))
            ]
        )
    assert names[0] == names[1]
    assert set(names[0]) == {"report", "report_2", "report_3"}


def test_cloned_template_stories_are_reproducible_in_serial_and_parallel_batches(tmp_path):
    template = Document()
    paragraph = template.sections[0].header.paragraphs[0]
    paragraph.text = "Old title"
    notice = template.sections[0].header.add_paragraph("Company notice ")
    add_bookmark(notice, "report", 20)
    add_hyperlink(notice, "Policy", "https://example.org/policy")
    path = tmp_path / "company.docx"
    template.save(path)
    sources = [tmp_path / "first.md", tmp_path / "second.md"]
    for source in sources:
        source.write_text(
            "# Report\n\n<!-- sectionbreak orientation=landscape -->\n\nBody.",
            encoding="utf-8",
        )
    config = RenderConfig(template=path)
    config.header.text = "New title {PAGE}"
    config.reproducibility.enabled = True
    serial = render_many(sources, tmp_path / "serial", config=config)
    parallel = render_many(sources, tmp_path / "parallel", config=config, jobs=2)
    assert all(item.ok for item in [*serial, *parallel])
    assert [item.output_path.read_bytes() for item in serial] == [
        item.output_path.read_bytes() for item in parallel
    ]


@pytest.mark.parametrize("kind", ["header", "footer"])
def test_overriding_story_text_keeps_existing_bookmark_references_valid(tmp_path, kind):
    template = Document()
    story = getattr(template.sections[0], kind)
    story.paragraphs[0].text = "Old text"
    add_bookmark(story.paragraphs[0], "company", 50)
    add_ref_field(template.add_paragraph(), "company", "Old text")
    path = tmp_path / "company.docx"
    template.save(path)
    config = RenderConfig(template=path)
    getattr(config, kind).text = "New text"
    result = Compiler(config).compile_string("Body.")
    roots = validated_docx_parts(result.output_bytes, config.validation)
    assert any(
        node.get(qn("w:name")) == "company"
        for root in roots.values()
        for node in root.iter(qn("w:bookmarkStart"))
    )
    assert (
        getattr(Document(BytesIO(result.output_bytes)).sections[0], kind).paragraphs[0].text
        == "New text"
    )


@pytest.mark.parametrize("kind", ["header", "footer"])
def test_story_with_only_a_table_accepts_a_text_override_without_losing_the_table(tmp_path, kind):
    template = Document()
    story = getattr(template.sections[0], kind)
    story.add_table(1, 1, Mm(60)).cell(0, 0).text = "Original table"
    story._element.remove(story.paragraphs[0]._p)
    path = tmp_path / "company.docx"
    template.save(path)
    config = RenderConfig(template=path)
    getattr(config, kind).text = "New text"
    result = Compiler(config).compile_string("Body.")
    actual = getattr(Document(BytesIO(result.output_bytes)).sections[0], kind)
    assert actual.paragraphs[0].text == "New text"
    assert actual.tables[0].cell(0, 0).text == "Original table"


@pytest.mark.parametrize("kind", ["header", "footer"])
def test_project_rebuilds_cached_output_that_lost_inherited_story_content(
    tmp_path, monkeypatch, kind
):
    import mddocx.project as project
    from mddocx import build_project
    from mddocx.render import headers_footers

    template = Document()
    story = getattr(template.sections[0], kind)
    story.paragraphs[0].text = "Old title"
    story.add_paragraph("Company notice")
    template.save(tmp_path / "company.docx")
    (tmp_path / "main.md").write_text(
        "Before.\n\n<!-- sectionbreak orientation=landscape -->\n\nAfter.", encoding="utf-8"
    )
    manifest = tmp_path / "mddocx.yml"
    manifest.write_text(
        f"version: 1\nsources: [main.md]\nrender:\n  template: company.docx\n  {kind}: New title\n",
        encoding="utf-8",
    )

    def legacy_paragraph(renderer, inherited):
        inherited.is_linked_to_previous = False
        paragraph = inherited.paragraphs[0]
        paragraph.clear()
        return paragraph, []

    with monkeypatch.context() as legacy:
        legacy.setattr(project, "_PROJECT_ENGINE_VERSION", "mddocx-project-v34")
        legacy.setattr(headers_footers, "_prepare_paragraph", legacy_paragraph)
        old = build_project(manifest)
        old_story = getattr(Document(old.output_path).sections[-1], kind)
        assert [p.text for p in old_story.paragraphs] == ["New title"]
        assert build_project(manifest).skipped
    updated = build_project(manifest)
    assert updated.built and updated.fingerprint != old.fingerprint
    updated_story = getattr(Document(updated.output_path).sections[-1], kind)
    assert [p.text for p in updated_story.paragraphs] == ["New title", "Company notice"]
    assert build_project(manifest).skipped
