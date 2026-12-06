from io import BytesIO

from docx import Document
from docx.oxml.ns import qn
from lxml import etree
import pytest

from mddocx import Compiler
from mddocx.ooxml.package import read_parts, write_parts


def _level(parts, paragraph):
    numbering = etree.fromstring(parts["word/numbering.xml"])
    properties = paragraph._p.pPr.numPr
    number = numbering.find(f"{qn('w:num')}[@{qn('w:numId')}='{properties.numId.val}']")
    abstract_id = number.find(qn("w:abstractNumId")).get(qn("w:val"))
    abstract = numbering.find(f"{qn('w:abstractNum')}[@{qn('w:abstractNumId')}='{abstract_id}']")
    return numbering, abstract.find(f"{qn('w:lvl')}[@{qn('w:ilvl')}='{properties.ilvl.val}']")


def test_nested_ordered_list_keeps_nondefault_start(tmp_path):
    source = tmp_path / "nested.md"
    source.write_text("- Parent\n\n  7. Seventh\n  8. Eighth\n", encoding="utf-8")
    compiler = Compiler()
    blob = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    paragraph = next(p for p in Document(BytesIO(blob)).paragraphs if p.text == "Seventh")
    _, level = _level(read_parts(blob), paragraph)
    assert level.find(qn("w:start")).get(qn("w:val")) == "7"
    assert compiler.verify(source, blob).ok


@pytest.mark.parametrize("change", ["ordered-to-bullet", "bullet-to-ordered", "start", "label"])
def test_verify_detects_independently_changed_list_markers(tmp_path, change):
    source = tmp_path / "list.md"
    text = "- First\n- Second\n" if change == "bullet-to-ordered" else "4. First\n5. Second\n"
    source.write_text(text, encoding="utf-8")
    compiler = Compiler()
    blob = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    assert compiler.verify(source, blob).ok
    parts = read_parts(blob)
    numbering, level = _level(parts, Document(BytesIO(blob)).paragraphs[0])
    if change == "start":
        level.find(qn("w:start")).set(qn("w:val"), "99")
    elif change == "label":
        level.find(qn("w:lvlText")).set(qn("w:val"), "No number")
    else:
        level.find(qn("w:numFmt")).set(
            qn("w:val"), "decimal" if change == "bullet-to-ordered" else "bullet"
        )
    parts["word/numbering.xml"] = etree.tostring(numbering)
    result = compiler.verify(source, write_parts(parts))
    assert not result.ok
    assert any(f.code == "VERIFY303" and f.part == "word/numbering.xml" for f in result.findings)


@pytest.mark.parametrize("renamed", [False, True])
def test_verify_reads_effective_start_override_and_relationship_bound_numbering(tmp_path, renamed):
    source = tmp_path / "list.md"
    source.write_text("4. First\n5. Second\n", encoding="utf-8")
    compiler = Compiler()
    blob = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    parts = read_parts(blob)
    paragraph = Document(BytesIO(blob)).paragraphs[0]
    root, level = _level(parts, paragraph)
    number_id = paragraph._p.pPr.numPr.numId.val
    number = root.find(f"{qn('w:num')}[@{qn('w:numId')}='{number_id}']")
    level.find(qn("w:start")).set(qn("w:val"), "1")
    override = etree.SubElement(number, qn("w:lvlOverride"), {qn("w:ilvl"): "0"})
    etree.SubElement(override, qn("w:startOverride"), {qn("w:val"): "4"})
    parts["word/numbering.xml"] = etree.tostring(root)
    if renamed:
        part = "word/lists/numbering.xml"
        parts[part] = parts.pop("word/numbering.xml")
        rels = etree.fromstring(parts["word/_rels/document.xml.rels"])
        next(node for node in rels if node.get("Type").endswith("/numbering")).set(
            "Target", "lists/numbering.xml"
        )
        parts["word/_rels/document.xml.rels"] = etree.tostring(rels)
        types = etree.fromstring(parts["[Content_Types].xml"])
        next(node for node in types if node.get("PartName") == "/word/numbering.xml").set(
            "PartName", "/" + part
        )
        parts["[Content_Types].xml"] = etree.tostring(types)
    result = compiler.verify(source, write_parts(parts))
    assert result.ok, result
