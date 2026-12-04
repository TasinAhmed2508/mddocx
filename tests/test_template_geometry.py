from io import BytesIO
import json

from docx import Document
from docx.enum.section import WD_SECTION
from docx.oxml.ns import qn
from docx.shared import Mm
from PIL import Image
import pytest

from mddocx import Compiler, RenderConfig, build_project
from mddocx.cli import main
from mddocx.diagnostics import MddocxError
from mddocx.template_inspection import inspect_template


def _template(path, *, multiple=False, partial=False):
    word = Document()
    first = word.sections[0]
    first.page_width, first.page_height = Mm(320), Mm(450)
    first.left_margin, first.right_margin = Mm(32), Mm(28)
    if multiple:
        word.add_section(WD_SECTION.NEW_PAGE)
    last = word.sections[-1]
    for name in ("pgSz", "pgMar"):
        element = last._sectPr.find(qn("w:" + name))
        if partial:
            element.attrib.clear()
        else:
            last._sectPr.remove(element)
    if partial:
        last._sectPr.find(qn("w:pgSz")).set(qn("w:w"), "18000")
        last._sectPr.find(qn("w:pgSz")).set(qn("w:orient"), "landscape")
        last._sectPr.find(qn("w:pgMar")).set(qn("w:left"), "0")
    word.save(path)


@pytest.mark.parametrize("multiple", [False, True])
@pytest.mark.parametrize("partial", [False, True])
def test_template_inspection_resolves_missing_geometry_without_modifying_source(
    tmp_path, capsys, multiple, partial
):
    template = tmp_path / "company.docx"
    _template(template, multiple=multiple, partial=partial)
    original = template.read_bytes()
    report = inspect_template(template)
    assert report.sections == (2 if multiple else 1)
    assert report.page_sizes[-1] == ("317.5×279.4 mm" if partial else "Letter portrait")
    assert report.margins_mm[-1] == {
        "top": 25.4,
        "bottom": 25.4,
        "left": 0.0 if partial else 25.4,
        "right": 25.4,
    }
    if multiple:
        assert report.page_sizes[0] == "320.0×450.0 mm"
        assert report.margins_mm[0]["left"] == 32.0
    assert main(["template", "inspect", str(template), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["page_sizes"] == report.page_sizes
    assert template.read_bytes() == original


@pytest.mark.parametrize("multiple", [False, True])
@pytest.mark.parametrize("preserve", [False, True])
@pytest.mark.parametrize("partial", [False, True])
def test_template_geometry_is_available_to_tables_images_notes_and_section_rotation(
    tmp_path, multiple, preserve, partial
):
    template = tmp_path / "company.docx"
    _template(template, multiple=multiple, partial=partial)
    original = template.read_bytes()
    Image.new("RGB", (1600, 100), "blue").save(tmp_path / "plot.png")
    config = RenderConfig(template=template, preserve_template_page_setup=preserve)
    config.table.auto_landscape = True
    config.table.landscape_min_columns = 2
    source = tmp_path / "report.md"
    source.write_text(
        "# Findings\n\n![Plot](plot.png)\n\nText.[^note]\n\n"
        "| A | B |\n| --- | --- |\n| 1 | $x^2$ |\n\nAfter table.\n\n"
        "[^note]: ![Note plot](plot.png)\n",
        encoding="utf-8",
    )
    result = Compiler(config).compile_file(source, source.with_suffix(".docx"))
    word = Document(BytesIO(result.output_bytes))
    assert word.tables and word.inline_shapes
    initial_width = (317.5 if partial else 215.9) if preserve else 210.0
    assert word.sections[-1].page_width.mm == pytest.approx(initial_width, abs=0.1)
    assert word.sections[-1].left_margin.mm == pytest.approx(
        (0.0 if partial else 25.4) if preserve else config.page.margins.left, abs=0.1
    )
    if multiple:
        assert word.sections[0].page_width.mm == pytest.approx(320 if preserve else 210, abs=0.1)
    assert any(section.page_width > section.page_height for section in word.sections)
    for section in word.sections:
        assert section.page_width is not None and section.page_height is not None
    final = word.sections[-1]
    assert word.inline_shapes[0].width <= final.page_width - final.left_margin - final.right_margin
    verification = Compiler(config).verify(source, result.output_bytes)
    assert {item.code for item in verification.findings} <= {"VERIFY304"}
    assert template.read_bytes() == original


@pytest.mark.parametrize("override", [False, True])
def test_template_headers_and_footers_are_preserved_or_configured_in_every_section(
    tmp_path, override
):
    template = tmp_path / "company.docx"
    _template(template, multiple=True)
    original = Document(template)
    original.add_paragraph("Company masthead")
    for index, section in enumerate(original.sections, 1):
        section.header.is_linked_to_previous = False
        section.footer.is_linked_to_previous = False
        section.header.paragraphs[0].text = f"Company header {index}"
        section.footer.paragraphs[0].text = f"Company footer {index}"
    original.save(template)
    config = RenderConfig(template=template)
    if override:
        config.header.text = "Report header"
        config.footer.text = "Report footer"
    result = Compiler(config).compile_string("Body.")
    word = Document(BytesIO(result.output_bytes))
    assert "Company masthead" in [paragraph.text for paragraph in word.paragraphs]
    for index, section in enumerate(word.sections, 1):
        assert section.header.paragraphs[0].text == (
            "Report header" if override else f"Company header {index}"
        )
        assert section.footer.paragraphs[0].text == (
            "Report footer" if override else f"Company footer {index}"
        )


def test_invalid_template_inspection_returns_package_diagnostic(tmp_path, capsys):
    template = tmp_path / "broken.docx"
    template.write_bytes(b"not a DOCX archive")
    with pytest.raises(MddocxError, match="DOCX401"):
        inspect_template(template)
    assert main(["template", "inspect", str(template), "--json"]) == 2
    output = capsys.readouterr()
    assert "DOCX401" in output.err and output.out == ""


def test_project_rebuilds_output_from_before_template_geometry_defaults(tmp_path, monkeypatch):
    import mddocx.project as project
    from mddocx.render import sections

    _template(tmp_path / "company.docx")
    (tmp_path / "main.md").write_text("Body.", encoding="utf-8")
    manifest = tmp_path / "mddocx.yml"
    manifest.write_text(
        "version: 1\nsources: [main.md]\noutput: report.docx\nrender:\n  template: company.docx\n",
        encoding="utf-8",
    )
    with monkeypatch.context() as legacy:
        legacy.setattr(project, "_PROJECT_ENGINE_VERSION", "mddocx-project-v27")
        legacy.setattr(sections, "ensure_section_geometry", lambda *_: None)
        legacy.setattr(sections, "validate_page_margins", lambda *_: None)
        old = build_project(manifest)
        assert Document(old.output_path).sections[0].page_width is None
        assert build_project(manifest).skipped
    updated = build_project(manifest)
    assert updated.built and updated.fingerprint != old.fingerprint
    assert Document(updated.output_path).sections[0].page_width.mm == pytest.approx(215.9, abs=0.1)
    assert build_project(manifest).skipped
