from io import BytesIO

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from lxml import etree
import pytest

from mddocx import Compiler, RenderConfig
from mddocx.ast.base import Document as AstDocument
from mddocx.ast.block import BibliographyBlock
from mddocx.styles import THEMES, ensure_styles
from mddocx.ooxml.package import read_parts


def _formatting(style):
    return tuple(
        etree.tostring(node, method="c14n") if node is not None else b""
        for node in (style.element.find(qn("w:rPr")), style.element.find(qn("w:pPr")))
    )


@pytest.mark.parametrize("preserve", [False, True])
@pytest.mark.parametrize("theme", sorted(THEMES))
def test_template_style_policy_applies_to_every_generated_style(tmp_path, preserve, theme):
    template = tmp_path / "template.docx"
    original = Document()
    ensure_styles(original, RenderConfig(theme="minimal"))
    names = [style.name for style in original.styles if style.name.startswith("MD ")]
    names += ["Footnote Text", "Footnote Reference"]
    for name in names:
        style = original.styles[name]
        style.font.name = "Courier New"
        style.font.size = Pt(24)
        style.font.color.rgb = RGBColor.from_string("CC0099")
        if style.type == WD_STYLE_TYPE.PARAGRAPH:
            style.paragraph_format.space_after = Pt(37)
            style.paragraph_format.keep_together = False
    original.save(template)
    template_bytes = template.read_bytes()
    config = RenderConfig(template=template, theme=theme, preserve_template_styles=preserve)
    config.fonts.body = "Times New Roman"
    config.fonts.headings = "Arial"
    config.fonts.code = "Consolas"
    fresh = Document()
    ensure_styles(fresh, config)
    source = tmp_path / "report.md"
    source.write_text(
        "# Results\n\n| Item | Value |\n| --- | --- |\n| A | 1 |\n\nTable: Readings\n",
        encoding="utf-8",
    )
    compiler = Compiler(config)
    result = compiler.compile_file(source, source.with_suffix(".docx"))
    actual = Document(BytesIO(result.output_bytes))
    generated_names = {style.name for style in fresh.styles if style.name.startswith("MD ")}
    for name in sorted(set(names) | generated_names):
        expected = original if preserve and name in original.styles else fresh
        assert _formatting(actual.styles[name]) == _formatting(expected.styles[name]), name
    assert template.read_bytes() == template_bytes
    assert actual.tables[0].cell(1, 0).text == "A"
    verification = compiler.verify(source, result.output_bytes)
    assert verification.checked_units == 3
    assert [finding.code for finding in verification.findings] == ["VERIFY304"]


def test_refreshing_canonical_styles_preserves_explicit_mapped_style_targets(tmp_path):
    template = tmp_path / "template.docx"
    original = Document()
    ensure_styles(original, RenderConfig(theme="minimal"))
    mapped = original.styles.add_style("Company Body", WD_STYLE_TYPE.PARAGRAPH)
    mapped.font.name = "Georgia"
    mapped.font.size = Pt(13)
    mapped.paragraph_format.left_indent = Pt(14)
    before = _formatting(mapped)
    original.save(template)
    config = RenderConfig(template=template, theme="report", preserve_template_styles=False)
    config.style_map.mapping["MD Normal"] = "Company Body"
    source = tmp_path / "report.md"
    source.write_text("Body text.", encoding="utf-8")
    result = Compiler(config).compile_file(source, source.with_suffix(".docx"))
    actual = Document(BytesIO(result.output_bytes))
    assert actual.paragraphs[0].style.name == "Company Body"
    assert _formatting(actual.styles["Company Body"]) == before
    assert actual.styles["MD Table Text"].base_style.name == "Company Body"
    assert (
        actual.paragraphs[0].runs[0].font.name or actual.paragraphs[0].style.font.name
    ) == "Georgia"


@pytest.mark.parametrize("preserve", [None, False, True])
def test_generated_title_abstract_and_bibliography_headings_use_their_style_font(
    tmp_path, preserve
):
    config = RenderConfig(title="Engineering report", theme="report")
    config.fonts.body = "Times New Roman"
    config.fonts.headings = "Arial"
    config.title_page.enabled = True
    config.abstract.text = "Summary text."
    if preserve is not None:
        original = Document()
        ensure_styles(original, RenderConfig(theme="minimal"))
        for name in ("MD Title", "MD Heading 1"):
            original.styles[name].font.name = "Courier New"
        config.template = tmp_path / "template.docx"
        original.save(config.template)
        config.preserve_template_styles = preserve
    result = Compiler(config).render(AstDocument(children=[BibliographyBlock()]))
    actual = Document(BytesIO(result.output_bytes))
    headings = [
        p for p in actual.paragraphs if p.text in {"Engineering report", "Abstract", "References"}
    ]
    assert len(headings) == 3
    for paragraph in headings:
        for run in paragraph.runs:
            assert (run.font.name or paragraph.style.font.name) == (
                "Courier New" if preserve else "Arial"
            )


def _effective_font(paragraph, run):
    if run.font.name:
        return run.font.name
    style = paragraph.style
    while style is not None:
        if style.font.name:
            return style.font.name
        style = style.base_style


@pytest.mark.parametrize("mapped", [False, True])
@pytest.mark.parametrize("preserve", [False, True])
@pytest.mark.parametrize(
    ("explicit_body", "explicit_code"), [(False, False), (True, False), (True, True)]
)
def test_template_run_fonts_keep_inheritance_and_explicit_overrides(
    tmp_path, mapped, preserve, explicit_body, explicit_code
):
    template = tmp_path / "template.docx"
    original = Document()
    ensure_styles(original, RenderConfig(theme="report"))
    style = (
        original.styles.add_style("Company Body", WD_STYLE_TYPE.PARAGRAPH)
        if mapped
        else original.styles["MD Normal"]
    )
    style.font.name = "Georgia"
    style.font.bold = True
    fonts = style.element.get_or_add_rPr().get_or_add_rFonts()
    fonts.set(qn("w:eastAsia"), "Microsoft YaHei")
    fonts.set(qn("w:cs"), "Nirmala UI")
    original.styles["MD Code"].font.name = "Courier New"
    original.styles["Footnote Text"].font.name = "Garamond"
    original.save(template)
    config = RenderConfig(template=template, theme="report", preserve_template_styles=preserve)
    config.fonts.bengali = None
    config.code.syntax_highlighting = False
    if mapped:
        config.style_map.mapping["MD Normal"] = "Company Body"
    if explicit_body:
        config.fonts.body = "Arial"
    if explicit_code:
        config.fonts.code = "Lucida Console"
    source = tmp_path / "report.md"
    source.write_text(
        "Plain **strong** *emphasis* `code` [linked](https://example.com).[^note]\n\n"
        "中文\n\nالعربية\n\n| Item |\n| --- |\n| Value |\n\n~~~text\nfenced\n~~~\n\n[^note]: Note text.",
        encoding="utf-8",
    )
    result = Compiler(config).compile_file(source, source.with_suffix(".docx"))
    actual = Document(BytesIO(result.output_bytes))
    inherited = mapped or preserve
    expected = "Arial" if explicit_body else "Georgia" if inherited else "Aptos"
    body = actual.paragraphs[0]
    assert _effective_font(body, body.runs[0]) == expected
    assert body.runs[0].bold is (None if inherited else False)
    assert next(run for run in body.runs if run.text == "strong").bold is True
    assert next(run for run in body.runs if run.text == "emphasis").italic is True
    assert next(run for run in body.runs if run.text == "code").font.name == (
        "Lucida Console" if explicit_code else "Consolas"
    )
    assert _effective_font(body, body.hyperlinks[0].runs[0]) == expected
    cell = actual.tables[0].cell(1, 0).paragraphs[0]
    table_expected = "Aptos" if mapped and preserve and not explicit_body else expected
    assert _effective_font(cell, cell.runs[0]) == table_expected
    fenced = next(p for p in actual.paragraphs if p.text == "fenced")
    assert _effective_font(fenced, fenced.runs[0]) == (
        "Lucida Console" if explicit_code else "Courier New" if preserve else "Consolas"
    )
    for text, slot in (("中文", "eastAsia"), ("العربية", "cs")):
        run = next(p for p in actual.paragraphs if p.text == text).runs[0]
        fonts = run._r.find("./" + qn("w:rPr") + "/" + qn("w:rFonts"))
        assert (fonts.get(qn("w:" + slot)) if fonts is not None else None) == (
            None if inherited else "Aptos"
        )
    notes = etree.fromstring(read_parts(result.output_bytes)["word/footnotes.xml"])
    note = next(r for r in notes.iter(qn("w:r")) if "".join(r.itertext()) == "Note text.")
    fonts = note.find("./" + qn("w:rPr") + "/" + qn("w:rFonts"))
    assert (fonts.get(qn("w:ascii")) if fonts is not None else None) == (
        "Arial" if explicit_body else None if preserve else "Aptos"
    )


@pytest.mark.parametrize("fallback", [False, True])
def test_explicit_script_fonts_override_preserved_template_slots(tmp_path, fallback):
    original = Document()
    ensure_styles(original, RenderConfig())
    original.styles["MD Normal"].font.name = "Georgia"
    template = tmp_path / "template.docx"
    original.save(template)
    config = RenderConfig(template=template)
    if fallback:
        config.fonts.fallback = ("Verdana",)
    else:
        config.fonts.east_asia = "Yu Gothic"
        config.fonts.complex_script = "Arial"
    result = Compiler(config).compile_string("中文\n\nالعربية")
    actual = Document(BytesIO(result.output_bytes))
    for p, slot, expected in zip(actual.paragraphs, ("eastAsia", "cs"), ("Yu Gothic", "Arial")):
        fonts = p.runs[0]._r.find("./" + qn("w:rPr") + "/" + qn("w:rFonts"))
        assert fonts.get(qn("w:" + slot)) == ("Verdana" if fallback else expected)
