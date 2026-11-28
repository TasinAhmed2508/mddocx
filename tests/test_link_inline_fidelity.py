from docx.oxml.ns import qn
from lxml import etree
import pytest

from mddocx import Compiler, RenderConfig, audit_docx_accessibility_bytes
from mddocx.ooxml.package import read_parts, write_parts


def _enabled(run, property_name):
    value = run.find("./" + qn("w:rPr") + "/" + qn("w:" + property_name))
    return value is not None and value.get(qn("w:val"), "1") not in {"0", "false"}


def test_adjacent_linked_equations_remain_separate_native_objects(tmp_path):
    source = tmp_path / "report.md"
    source.write_text(r"\(a\)[\(x\)\(y\)](https://example.com)\(z\)", encoding="utf-8")
    compiler = Compiler()
    result = compiler.compile_file(source, source.with_suffix(".docx"))
    root = etree.fromstring(read_parts(result.output_bytes)["word/document.xml"])
    assert len(list(root.iter(qn("m:oMath")))) == 4
    link = next(root.iter(qn("w:hyperlink")))
    assert len(list(link.iter(qn("m:oMath")))) == 2
    assert compiler.verify(source, result.output_bytes).ok


@pytest.mark.parametrize("linked", [False, True])
def test_single_row_data_table_with_math_is_still_audited_as_semantic(linked):
    formula = r"\(x\)"
    if linked:
        formula = f"[{formula}](https://example.com)"
    blob = (
        Compiler()
        .compile_string(f"<table><tr><td>Value</td><td>{formula}</td></tr></table>")
        .output_bytes
    )
    audit = audit_docx_accessibility_bytes(blob)
    assert audit.semantic_tables == 1 and audit.tables_missing_header == 1
    assert audit.empty_hyperlinks == 0


@pytest.mark.parametrize("latex", ["x^2", r"\unknownlabelcommand{x}"])
def test_numbered_equation_layout_is_not_a_semantic_data_table_even_after_fallback(latex):
    blob = Compiler().compile_string(f"$$\n{latex}\n$$ {{#equation}}").output_bytes
    audit = audit_docx_accessibility_bytes(blob)
    assert audit.semantic_tables == 0 and audit.tables_missing_header == 0


@pytest.mark.parametrize("surface", ["body", "table", "footnote", "endnote"])
@pytest.mark.parametrize("href", ["#target", "https://example.com/report"])
def test_links_preserve_rich_inline_content_and_native_math(tmp_path, surface, href):
    content = (
        f'[plain **bold** *italic* ~~gone~~ `code` $x^2$<br>tail]({href} "Label title") '
        f"and **[outer]({href})**."
    )
    markdown = "# Target {#target}\n\n"
    if surface == "table":
        markdown += "| Link |\n| --- |\n| " + content + " |"
    elif surface in {"footnote", "endnote"}:
        markdown += "Review.[^note]\n\n[^note]: " + content
    else:
        markdown += content
    config = RenderConfig()
    config.fonts.code = "Consolas"
    if surface in {"footnote", "endnote"}:
        config.notes.style = surface
    source = tmp_path / "report.md"
    source.write_text(markdown, encoding="utf-8")
    compiler = Compiler(config)
    result = compiler.compile_file(source, source.with_suffix(".docx"))
    parts = read_parts(result.output_bytes)
    name = f"word/{surface}s.xml" if surface in {"footnote", "endnote"} else "word/document.xml"
    root = etree.fromstring(parts[name])
    first, second = root.iter(qn("w:hyperlink"))
    assert len(list(first.iter(qn("m:oMath")))) == 1
    assert first.get(qn("w:tooltip")) == "Label title"
    runs = {"".join(run.itertext()): run for run in first.iter(qn("w:r"))}
    assert _enabled(runs["bold"], "b")
    assert _enabled(runs["italic"], "i")
    assert _enabled(runs["gone"], "strike")
    fonts = runs["code"].find("./" + qn("w:rPr") + "/" + qn("w:rFonts"))
    assert fonts.get(qn("w:ascii")) == "Consolas"
    assert len(list(first.iter(qn("w:br")))) == 1
    assert _enabled(next(second.iter(qn("w:r"))), "b")
    if href.startswith("#"):
        assert first.get(qn("w:anchor")) == "target"
    else:
        rel_name = name.rsplit("/", 1)[0] + "/_rels/" + name.rsplit("/", 1)[1] + ".rels"
        rels = etree.fromstring(parts[rel_name])
        assert (
            next(rel for rel in rels if rel.get("Id") == first.get(qn("r:id"))).get("Target")
            == href
        )
    assert compiler.verify(source, result.output_bytes).ok
    math = next(first.iter(qn("m:oMath")))
    math.getparent().remove(math)
    parts[name] = etree.tostring(root)
    assert any(
        finding.code == "VERIFY303"
        for finding in compiler.verify(source, write_parts(parts)).findings
    )
