from copy import deepcopy
import json
from pathlib import Path

from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from lxml import etree
import pytest

from mddocx import Compiler, RenderConfig
from mddocx.cli import main
from mddocx.inspection import NS
from mddocx.ooxml.fields import read_field_instructions, read_story_fields
from mddocx.ooxml.package import read_parts, write_parts
from mddocx.render.renderer import DocxRenderer


def _case(tmp_path, *, title="Contents", levels=(1, 3)):
    source = tmp_path / "main.md"
    source.write_text(
        "# Introduction {#intro}\n\nBody.\n\n## Methods {#methods}\n\nEnd.", encoding="utf-8"
    )
    config = RenderConfig()
    config.toc.enabled = True
    config.toc.title = title
    config.toc.min_level, config.toc.max_level = levels
    compiler = Compiler(config)
    blob = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    return source, compiler, blob


def _read(blob):
    parts = read_parts(blob)
    root = etree.fromstring(parts["word/document.xml"])
    field = next(item for item in read_story_fields(root) if item.words[:1] == ("TOC",))
    return parts, root, field


def _save(parts, root):
    parts["word/document.xml"] = etree.tostring(root)
    return write_parts(parts)


@pytest.mark.parametrize(
    "title,levels", [("Contents", (1, 3)), (None, (2, 4)), ("", (9, 9)), ("সূচিপত্র", (0, 20))]
)
def test_native_toc_verifies_offline_with_effective_settings(tmp_path, monkeypatch, title, levels):
    source, compiler, blob = _case(tmp_path, title=title, levels=levels)

    def forbidden(*args, **kwargs):
        pytest.fail("Verification must not invoke rendering or the network")

    monkeypatch.setattr(DocxRenderer, "render", forbidden)
    monkeypatch.setattr("socket.create_connection", forbidden)
    result = compiler.verify(source, blob)
    assert result.ok, result.to_json()
    assert result.checked_units == 6 + bool(title)


@pytest.mark.parametrize(
    "edit",
    [
        "command",
        "range",
        "switch",
        "control",
        "missing",
        "literal",
        "title",
        "prefix",
        "suffix",
        "unclosed",
    ],
)
def test_independently_edited_toc_instructions_and_surrounding_text_report_drift(tmp_path, edit):
    source, compiler, blob = _case(tmp_path)
    parts, root, field = _read(blob)
    paragraph = field.begin.getparent().getparent()
    instruction = paragraph.find(".//w:instrText", NS)
    if edit == "command":
        instruction.text = instruction.text.replace("TOC", "INDEX")
    elif edit == "range":
        instruction.text = instruction.text.replace("1-3", "1-2")
    elif edit == "switch":
        instruction.text = instruction.text.replace(r"\h", r"\f")
    elif edit == "control":
        instruction.text += "\r"
    elif edit == "missing":
        paragraph.getparent().remove(paragraph)
    elif edit == "literal":
        for run in list(paragraph):
            if run.find("w:fldChar", NS) is not None or run.find("w:instrText", NS) is not None:
                paragraph.remove(run)
    elif edit == "title":
        paragraph.getprevious().find(".//w:t", NS).text = "Changed title"
    elif edit == "unclosed":
        end_run = field.end.getparent()
        paragraph.remove(end_run)
    else:
        run = OxmlElement("w:r")
        text = OxmlElement("w:t")
        text.text = "Unexpected text"
        run.append(text)
        if edit == "prefix":
            field.begin.getparent().addprevious(run)
        else:
            paragraph.append(run)
    result = compiler.verify(source, _save(parts, root))
    assert not result.ok
    assert any(item.code in {"VERIFY301", "VERIFY303"} for item in result.findings)
    assert not any(item.code == "VERIFY304" for item in result.findings)


def _run(tag, text=None, **attrs):
    run = OxmlElement("w:r")
    child = OxmlElement(tag)
    child.text = text
    for name, value in attrs.items():
        child.set(qn("w:" + name), value)
    run.append(child)
    return run


def _expanded_toc(root, field, *, sdt=False):
    first = field.begin.getparent().getparent()
    last = OxmlElement("w:p")
    last.append(_run("w:t", "Methods "))
    last.append(_run("w:fldChar", fldCharType="begin"))
    last.append(_run("w:instrText", r" PAGEREF methods \h "))
    last.append(_run("w:fldChar", fldCharType="separate"))
    last.append(_run("w:t", "2"))
    last.append(_run("w:fldChar", fldCharType="end"))
    last.append(field.end.getparent())
    middle = OxmlElement("w:p")
    middle.append(_run("w:t", "Introduction\t1"))
    first.addnext(middle)
    middle.addnext(last)
    if sdt:
        wrapper = OxmlElement("w:sdt")
        content = OxmlElement("w:sdtContent")
        wrapper.append(content)
        first.addprevious(wrapper)
        for paragraph in [first, middle, last]:
            content.append(paragraph)
    return first, middle, last


@pytest.mark.parametrize("sdt", [False, True])
def test_word_updated_toc_spans_paragraphs_and_preserves_body_order(tmp_path, sdt):
    source, compiler, blob = _case(tmp_path)
    parts, root, field = _read(blob)
    _expanded_toc(root, field, sdt=sdt)
    result = compiler.verify(source, _save(parts, root))
    assert result.ok, result.to_json()
    assert list(read_field_instructions(root))[:2] == [
        ("TOC", r"\o", "1-3", r"\h", r"\z", r"\u"),
        ("PAGEREF", "methods", r"\h"),
    ]
    paragraphs = root.xpath(".//w:p[w:r/w:t='Body.']", namespaces=NS)
    assert len(paragraphs) == 1
    paragraphs[0].getparent().remove(paragraphs[0])
    result = compiler.verify(source, _save(parts, root))
    assert any(item.code == "VERIFY301" and item.line == 3 for item in result.findings)


def test_simple_toc_field_and_cached_result_changes_verify(tmp_path):
    source, compiler, blob = _case(tmp_path)
    parts, root, field = _read(blob)
    paragraph = field.begin.getparent().getparent()
    simple = OxmlElement("w:fldSimple")
    simple.set(qn("w:instr"), ' TOC \\o "1-3" \\h \\z \\u ')
    simple.append(_run("w:t", "Updated contents and page numbers"))
    for run in list(paragraph):
        if run.tag != qn("w:pPr"):
            paragraph.remove(run)
    paragraph.append(simple)
    result = compiler.verify(source, _save(parts, root))
    assert result.ok, result.to_json()
    before = etree.tostring(root)
    (actual,) = read_story_fields(root)
    assert actual.begin is simple and actual.end is simple
    assert etree.tostring(root) == before


def test_toc_range_cannot_hide_a_source_paragraph(tmp_path):
    source, compiler, blob = _case(tmp_path)
    parts, root, field = _read(blob)
    body_paragraph = root.xpath(".//w:p[w:r/w:t='Body.']", namespaces=NS)[0]
    body_paragraph.append(field.end.getparent())
    result = compiler.verify(source, _save(parts, root))
    assert not result.ok
    assert any(item.code == "VERIFY301" for item in result.findings)


def test_cached_toc_math_cannot_disable_source_equation_checks(tmp_path):
    source, compiler, _ = _case(tmp_path)
    source.write_text("# Formula $x+1$ {#intro}\n\nBody.", encoding="utf-8")
    blob = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    parts, root, field = _read(blob)
    _, middle, _ = _expanded_toc(root, field)
    original = root.find(".//m:oMath", NS)
    middle.append(deepcopy(original))
    assert compiler.verify(source, _save(parts, root)).ok
    original.find(".//m:t", NS).text = "y"
    result = compiler.verify(source, _save(parts, root))
    assert any(item.code == "VERIFY303" and item.line == 1 for item in result.findings)


@pytest.mark.parametrize("where", ["prefix", "suffix", "nested-toc"])
def test_empty_fields_cannot_hide_at_toc_boundaries(tmp_path, where):
    source, compiler, blob = _case(tmp_path)
    parts, root, field = _read(blob)
    paragraph = field.begin.getparent().getparent()
    intruder = OxmlElement("w:fldSimple")
    intruder.set(qn("w:instr"), 'TOC \\o "1-3" \\h \\z \\u' if where == "nested-toc" else "DATE")
    if where == "prefix":
        field.begin.getparent().addprevious(intruder)
    elif where == "suffix":
        paragraph.append(intruder)
    else:
        for text in paragraph.findall(".//w:t", NS):
            text.text = ""
        field.end.getparent().addprevious(intruder)
    result = compiler.verify(source, _save(parts, root))
    assert not result.ok
    assert any(item.code == "VERIFY303" for item in result.findings)


def test_toc_in_a_table_reports_incomplete_coverage_instead_of_a_clean_match(tmp_path):
    source, compiler, blob = _case(tmp_path)
    parts, root, field = _read(blob)
    paragraph = field.begin.getparent().getparent()
    table = OxmlElement("w:tbl")
    properties = OxmlElement("w:tblPr")
    grid = OxmlElement("w:tblGrid")
    column = OxmlElement("w:gridCol")
    column.set(qn("w:w"), "2000")
    grid.append(column)
    row = OxmlElement("w:tr")
    cell = OxmlElement("w:tc")
    cell.append(OxmlElement("w:tcPr"))
    paragraph.addprevious(table)
    cell.append(paragraph)
    row.append(cell)
    table.extend([properties, grid, row])
    result = compiler.verify(source, _save(parts, root))
    assert any(
        item.code == "VERIFY304" and item.part == "word/document.xml" for item in result.findings
    )


def test_toc_cli_and_front_matter_settings_match_conversion(tmp_path, capsys):
    source, _, _ = _case(tmp_path)
    output = source.with_suffix(".docx")
    assert main([str(source), "-o", str(output), "--toc"]) == 0
    capsys.readouterr()
    assert main(["verify", str(source), str(output), "--toc", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"]
    source.write_text("---\ntoc: true\n---\n\n# Heading\n\nText.", encoding="utf-8")
    compiler = Compiler()
    result = compiler.compile_file(source, output)
    assert compiler.verify(source, result.output_bytes).ok


def test_full_technical_report_verifies_after_conversion(tmp_path):
    fixture = Path(__file__).parent / "fixtures" / "technical_report" / "report.md"
    compiler = Compiler()
    result = compiler.compile_file(fixture, tmp_path / "report.docx")
    verification = compiler.verify(fixture, result.output_bytes)
    assert verification.ok, verification.to_json()


@pytest.mark.parametrize("heading", ["", "# Measurements\n\n"])
def test_toc_preserves_landscape_table_and_portrait_restoration_checks(tmp_path, heading):
    source = tmp_path / "wide.md"
    row = "|" + "|".join(["Value"] * 12) + "|"
    separator = "|" + "|".join(["---"] * 12) + "|"
    source.write_text(
        heading + row + "\n" + separator + "\n" + row + "\n\nAfter.", encoding="utf-8"
    )
    config = RenderConfig()
    config.toc.enabled = True
    config.table.auto_landscape = True
    compiler = Compiler(config)
    result = compiler.compile_file(source, source.with_suffix(".docx"))
    verification = compiler.verify(source, result.output_bytes)
    assert verification.ok, verification.to_json()
