from io import BytesIO
from copy import deepcopy
import json

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from lxml import etree
import pytest

from mddocx import Compiler, RenderConfig
from mddocx.cli import main
from mddocx.inspection import NS
from mddocx.ooxml import bangla
from mddocx.ooxml.fields import read_story_fields
from mddocx.ooxml.package import read_parts, write_parts
from mddocx.render.renderer import DocxRenderer


def _config():
    config = RenderConfig(title="Research report", author="A. Researcher")
    config.title_page.enabled = True
    config.title_page.subtitle = "Methods and results"
    config.title_page.organization = "Research laboratory"
    config.title_page.date = "2026-11-30"
    config.abstract.text = "We preserve editable content."
    config.abstract.keywords = ("compiler", "Word")
    config.toc.enabled = True
    return config


def _case(tmp_path, config=None, markdown="# Findings\n\nBody."):
    source = tmp_path / "report.md"
    source.write_text(markdown, encoding="utf-8")
    compiler = Compiler(config or _config())
    blob = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    return source, compiler, blob


def _read(blob):
    parts = read_parts(blob)
    return parts, etree.fromstring(parts["word/document.xml"])


def _save(parts, root):
    parts["word/document.xml"] = etree.tostring(root)
    return write_parts(parts)


def test_complete_front_matter_verifies_without_rendering_or_network(tmp_path, monkeypatch):
    source, compiler, blob = _case(tmp_path)

    def forbidden(*args, **kwargs):
        pytest.fail("Offline verification must not invoke rendering or networking")

    monkeypatch.setattr(DocxRenderer, "render", forbidden)
    monkeypatch.setattr("socket.create_connection", forbidden)
    result = compiler.verify(source, blob)
    assert result.ok, result.to_json()
    assert result.checked_units == 14
    assert [p.text for p in Document(BytesIO(blob)).paragraphs][:5] == [
        "Research report",
        "Methods and results",
        "A. Researcher",
        "Research laboratory",
        "2026-11-30",
    ]


@pytest.mark.parametrize(
    "date",
    [
        None,
        "",
        "2026-11-30",
        "Date: {DATE}",
        "{CREATEDATE}",
        "{SAVEDATE}",
        "{AUTHOR}",
        "{PAGE}/{NUMPAGES}",
        "{SECTION}/{SECTIONPAGES}",
        "{FILENAME}",
        "{TITLE} / {SUBJECT}",
        "{DOCPROPERTY:Project Name}",
        "{unknown}",
        "Line 1\nLine 2\t{date}",
    ],
)
def test_static_and_native_title_date_templates_verify(tmp_path, date):
    config = _config()
    config.title_page.date = date
    source, compiler, blob = _case(tmp_path, config)
    result = compiler.verify(source, blob)
    assert result.ok, result.to_json()


@pytest.mark.parametrize(
    "part",
    [
        "title",
        "subtitle",
        "author",
        "organization",
        "date",
        "abstract",
        "keywords",
        "break",
        "title-style",
    ],
)
def test_edited_front_matter_text_roles_and_breaks_are_detected(tmp_path, part):
    source, compiler, blob = _case(tmp_path)
    parts, root = _read(blob)
    expected_text = {
        "title": "Research report",
        "subtitle": "Methods and results",
        "author": "A. Researcher",
        "organization": "Research laboratory",
        "date": "2026-11-30",
        "abstract": "We preserve editable content.",
        "keywords": "compiler, Word",
    }
    if part == "break":
        marker = root.find(".//w:br[@w:type='page']", NS)
        marker.getparent().remove(marker)
    elif part == "title-style":
        root.find(".//w:pPr/w:pStyle[@w:val='MDTitle']", NS).set(qn("w:val"), "MDNormal")
    else:
        (node,) = root.xpath(".//w:t[text()=$text]", namespaces=NS, text=expected_text[part])
        node.text = "Changed value"
    result = compiler.verify(source, _save(parts, root))
    assert not result.ok
    assert any(item.code == "VERIFY303" for item in result.findings)
    assert not any(item.code == "VERIFY304" for item in result.findings)


@pytest.mark.parametrize(
    "edit", ["command", "format", "control", "literal", "missing-end", "simple", "cache"]
)
def test_native_date_instructions_are_checked_independently_of_cached_values(tmp_path, edit):
    config = _config()
    config.title_page.date = "Date: {DATE}"
    source, compiler, blob = _case(tmp_path, config)
    parts, root = _read(blob)
    field = next(item for item in read_story_fields(root) if item.words[:1] == ("DATE",))
    paragraph = field.begin.getparent().getparent()
    instruction = paragraph.find(".//w:instrText", NS)
    if edit == "command":
        instruction.text = instruction.text.replace("DATE", "CREATEDATE")
    elif edit == "format":
        instruction.text = instruction.text.replace("MMMM d, yyyy", "yyyy-MM-dd")
    elif edit == "control":
        instruction.text += "\r"
    elif edit == "missing-end":
        paragraph.remove(field.end.getparent())
    elif edit == "literal":
        for run in list(paragraph):
            if run.find("w:fldChar", NS) is not None or run.find("w:instrText", NS) is not None:
                paragraph.remove(run)
    elif edit == "simple":
        simple = OxmlElement("w:fldSimple")
        simple.set(qn("w:instr"), ' DATE \\@ "MMMM d, yyyy" ')
        paragraph.append(simple)
        for run in list(paragraph):
            if run.tag == qn("w:r") and (
                run.find("w:fldChar", NS) is not None or run.find("w:instrText", NS) is not None
            ):
                paragraph.remove(run)
    else:
        run = OxmlElement("w:r")
        text = OxmlElement("w:t")
        text.text = "November 30, 2026"
        run.append(text)
        field.end.getparent().addprevious(run)
    result = compiler.verify(source, _save(parts, root))
    assert result.ok is (edit in {"simple", "cache"}), result.to_json()


@pytest.mark.parametrize(
    "mode", ["empty-title-page", "subtitle-only", "keywords-only", "no-break", "multiline"]
)
def test_front_matter_optional_surfaces_and_plain_text_breaks(tmp_path, mode):
    config = RenderConfig()
    config.title_page.enabled = True
    if mode == "subtitle-only":
        config.title_page.subtitle = "Only subtitle"
    elif mode == "keywords-only":
        config.abstract.keywords = ("one", "two")
    elif mode == "no-break":
        config.title = "Report"
        config.title_page.page_break_after = False
    elif mode == "multiline":
        config.title = "Report\nTitle"
        config.title_page.organization = "One\r\nTwo"
        config.abstract.text = "First\tpart\nSecond part"
        config.abstract.keywords = ("one\ntwo",)
    source, compiler, blob = _case(tmp_path, config)
    result = compiler.verify(source, blob)
    assert result.ok, result.to_json()
    if mode == "subtitle-only":
        assert Document(BytesIO(blob)).paragraphs[0].text == "Untitled Document"


@pytest.mark.parametrize("font", [None, "SutonnyMJ", "Nirmala UI"])
def test_mixed_script_front_matter_preserves_unicode_source_and_verifies(
    tmp_path, monkeypatch, font
):
    monkeypatch.setattr(bangla, "is_font_installed", lambda _: True)
    config = _config()
    config.title = "গবেষণা Report"
    config.title_page.subtitle = "বাংলা English"
    config.author = "গবেষক Author"
    config.abstract.text = "বাংলা এবং English content."
    config.abstract.title = "সারসংক্ষেপ"
    config.abstract.keywords = ("বাংলা", "English")
    config.fonts.bengali = font
    source, compiler, blob = _case(tmp_path, config)
    result = compiler.verify(source, blob)
    assert result.ok, result.to_json()
    assert compiler.config.title == "গবেষণা Report"


def test_front_matter_cli_and_front_matter_metadata_use_matching_settings(tmp_path, capsys):
    source = tmp_path / "main.md"
    source.write_text("# Findings\n\nBody.", encoding="utf-8")
    output = source.with_suffix(".docx")
    options = [
        "--title",
        "Report",
        "--title-page",
        "--subtitle",
        "Details",
        "--author",
        "Author",
        "--organization",
        "Laboratory",
        "--abstract",
        "Abstract text",
        "--keyword",
        "compiler",
        "--toc",
    ]
    assert main([str(source), "-o", str(output), *options]) == 0
    capsys.readouterr()
    assert main(["verify", str(source), str(output), *options, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"]
    source.write_text(
        "---\ntitle: Report\nsubtitle: Details\nauthor: Author\norganization: Laboratory\ntitle_date: '2026-11-30'\nabstract: Summary\nkeywords: [one, two]\ntoc: true\n---\n\n# Findings\n\nBody.",
        encoding="utf-8",
    )
    compiler = Compiler()
    blob = compiler.compile_file(source, output).output_bytes
    assert compiler.verify(source, blob).ok


def test_field_template_text_sanitization_is_consistent_with_other_front_matter(tmp_path):
    config = _config()
    config.title_page.date = "Date\x00: 2026\nNext"
    source, compiler, blob = _case(tmp_path, config)
    assert compiler.verify(source, blob).ok
    assert "Date: 2026\nNext" in [p.text for p in Document(BytesIO(blob)).paragraphs]


def test_field_template_cached_author_text_is_sanitized_without_changing_field_instructions():
    from mddocx.ooxml.fields import render_field_template

    document = Document()
    paragraph = document.add_paragraph()
    render_field_template(paragraph, "By {AUTHOR}", {"AUTHOR": "A\x00uthor"})
    assert paragraph.text == "By Author"
    assert [item.words for item in read_story_fields(paragraph._p)] == [("AUTHOR",)]


@pytest.mark.parametrize("name", ["title", "author", "subject", "keywords", "comments"])
def test_document_properties_use_the_same_xml_text_sanitization_as_visible_front_matter(
    tmp_path, name
):
    config = _config()
    setattr(config, name, "Valid\x00 value")
    config.title_page.date = "{AUTHOR}"
    source, compiler, blob = _case(tmp_path, config)
    assert getattr(Document(BytesIO(blob)).core_properties, name) == "Valid value"
    assert compiler.verify(source, blob).ok
    assert getattr(compiler.config, name) == "Valid\x00 value"


def test_hidden_word_bookmarks_do_not_replace_source_heading_bookmark_checks(tmp_path):
    from mddocx.ooxml.fields import add_bookmark
    from docx.text.paragraph import Paragraph

    source, compiler, blob = _case(tmp_path)
    parts, root = _read(blob)
    headings = root.xpath(".//w:p[w:pPr/w:pStyle[@w:val='MDHeading1']]", namespaces=NS)
    for index, heading in enumerate(headings):
        add_bookmark(Paragraph(heading, None), f"_Toc{index}", 1000 + index)
    assert compiler.verify(source, _save(parts, root)).ok
    source_heading = headings[-1]
    marker = next(
        item
        for item in source_heading.findall("w:bookmarkStart", NS)
        if not item.get(qn("w:name")).startswith("_")
    )
    ident = marker.get(qn("w:id"))
    source_heading.remove(marker)
    source_heading.remove(source_heading.find(f"w:bookmarkEnd[@w:id='{ident}']", NS))
    result = compiler.verify(source, _save(parts, root))
    assert any(item.code == "VERIFY303" and item.line == 1 for item in result.findings)


@pytest.mark.parametrize("heading", ["", "# Measurements\n\n"])
def test_front_matter_does_not_change_section_scoped_captions_or_landscape_restoration(
    tmp_path, heading
):
    config = _config()
    config.table.auto_landscape = True
    config.references.caption_number_format = "section"
    config.references.equation_number_format = "section"
    row = "|" + "|".join(["Value"] * 12) + "|"
    separator = "|" + "|".join(["---"] * 12) + "|"
    markdown = (
        heading
        + row
        + "\n"
        + separator
        + "\n"
        + row
        + "\n\nTable: Measurements {#tbl}\n\nAfter [Table @tbl]."
    )
    source, compiler, blob = _case(tmp_path, config, markdown)
    result = compiler.verify(source, blob)
    assert result.ok, result.to_json()
    assert "Table 1.1" in "\n".join(p.text for p in Document(BytesIO(blob)).paragraphs)


def test_cached_date_math_cannot_disable_body_equation_checks(tmp_path):
    config = _config()
    config.title_page.date = "{DATE}"
    source, compiler, blob = _case(tmp_path, config, "# Findings\n\nFormula $x+1$.")
    parts, root = _read(blob)
    equation = root.find(".//m:oMath", NS)
    field = next(item for item in read_story_fields(root) if item.words[:1] == ("DATE",))
    field.end.getparent().addprevious(deepcopy(equation))
    assert compiler.verify(source, _save(parts, root)).ok
    equation.find(".//m:t", NS).text = "y"
    result = compiler.verify(source, _save(parts, root))
    assert any(item.code == "VERIFY303" and item.line == 3 for item in result.findings)


def test_textbox_math_cannot_disable_body_equation_checks(tmp_path):
    source, compiler, blob = _case(tmp_path, markdown="# Findings\n\nFormula $x+1$.")
    parts, root = _read(blob)
    equation = root.find(".//m:oMath", NS)
    run = OxmlElement("w:r")
    picture = OxmlElement("w:pict")
    shape = etree.SubElement(picture, "{urn:schemas-microsoft-com:vml}rect")
    shape.set("id", "MathTextBox")
    shape.set("style", "width:120pt;height:40pt")
    textbox = etree.SubElement(shape, "{urn:schemas-microsoft-com:vml}textbox")
    content = OxmlElement("w:txbxContent")
    paragraph = OxmlElement("w:p")
    paragraph.append(deepcopy(equation))
    content.append(paragraph)
    textbox.append(content)
    run.append(picture)
    equation.getparent().append(run)
    equation.find(".//m:t", NS).text = "y"
    result = compiler.verify(source, _save(parts, root))
    assert any(item.code == "VERIFY303" and item.line == 3 for item in result.findings)


def test_shared_field_template_sanitizes_header_and_footer_text(tmp_path):
    from mddocx import HeaderConfig, FooterConfig

    config = _config()
    config.header = HeaderConfig(enabled=True, text="Header\x00{PAGE}")
    config.footer = FooterConfig(enabled=True, text="Footer\x00{DATE}")
    _, _, blob = _case(tmp_path, config)
    word = Document(BytesIO(blob))
    assert word.sections[0].header.paragraphs[0].text == "Header1"
    assert word.sections[0].footer.paragraphs[0].text == "Footer"
    assert [item.words for item in read_story_fields(word.sections[0].header._element)] == [
        ("PAGE",)
    ]
