from docx.oxml.ns import qn
from lxml import etree
import pytest

from mddocx import Compiler, inspect_docx_bytes
from mddocx.ooxml.package import read_parts, write_parts
from mddocx.ooxml.sequence import get_or_add


def _case(tmp_path, markdown="## Findings\n\nBody."):
    source = tmp_path / "report.md"
    source.write_text(markdown, encoding="utf-8")
    compiler = Compiler()
    blob = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    parts = read_parts(blob)
    return (
        compiler,
        source,
        parts,
        etree.fromstring(parts["word/document.xml"]),
        etree.fromstring(parts["word/styles.xml"]),
    )


def _style(root, ident):
    return root.find(f"{qn('w:style')}[@{qn('w:styleId')}='{ident}']")


def _write(parts, document, styles):
    parts["word/document.xml"] = etree.tostring(document)
    parts["word/styles.xml"] = etree.tostring(styles)
    return write_parts(parts)


@pytest.mark.parametrize("value", ["0", "9", "invalid", "10"])
def test_verification_detects_changed_native_heading_level(tmp_path, value):
    source = tmp_path / "report.md"
    source.write_text("## Findings\n\nBody.", encoding="utf-8")
    compiler = Compiler()
    blob = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    assert compiler.verify(source, blob).ok
    parts = read_parts(blob)
    root = etree.fromstring(parts["word/document.xml"])
    heading = root.find(f"{qn('w:body')}/{qn('w:p')}")
    get_or_add(heading.find(qn("w:pPr")), "w:outlineLvl").set(qn("w:val"), value)
    parts["word/document.xml"] = etree.tostring(root)
    changed = write_parts(parts)
    result = compiler.verify(source, changed)
    assert any(f.code == "VERIFY303" for f in result.findings)
    if value in {"invalid", "10"}:
        assert any(f.code == "VERIFY304" and f.part == "word/document.xml" for f in result.findings)
    assert inspect_docx_bytes(changed).headings == (1 if value == "0" else 0)


@pytest.mark.parametrize("inherited", [False, True])
@pytest.mark.parametrize("value", ["0", "9"])
def test_verification_detects_changed_style_outline(tmp_path, inherited, value):
    compiler, source, parts, document, styles = _case(tmp_path)
    style = _style(styles, "MDHeading2")
    if inherited:
        properties = style.find(qn("w:pPr"))
        properties.remove(properties.find(qn("w:outlineLvl")))
        style = _style(styles, "Heading2")
    get_or_add(style.find(qn("w:pPr")), "w:outlineLvl").set(qn("w:val"), value)
    changed = _write(parts, document, styles)
    result = compiler.verify(source, changed)
    expected_code = "VERIFY304" if inherited else "VERIFY303"
    assert any(f.code == expected_code for f in result.findings)
    assert inspect_docx_bytes(changed).headings == (1 if inherited or value == "0" else 0)


@pytest.mark.parametrize("inherited", [False, True])
def test_arbitrary_style_ids_and_names_keep_native_heading_semantics(tmp_path, inherited):
    compiler, source, parts, document, styles = _case(tmp_path)
    style = _style(styles, "MDHeading2")
    style.set(qn("w:styleId"), "CompanySection")
    style.find(qn("w:name")).set(qn("w:val"), "Company section")
    if inherited:
        properties = style.find(qn("w:pPr"))
        properties.remove(properties.find(qn("w:outlineLvl")))
    paragraph = document.find(f"{qn('w:body')}/{qn('w:p')}")
    paragraph.find(f"{qn('w:pPr')}/{qn('w:pStyle')}").set(qn("w:val"), "CompanySection")
    changed = _write(parts, document, styles)
    assert compiler.verify(source, changed).ok
    assert inspect_docx_bytes(changed).headings == 1


@pytest.mark.parametrize("target", ["nested/styles-alt.xml", "/word/nested/styles-alt.xml"])
def test_styles_are_read_from_the_document_relationship(tmp_path, target):
    compiler, source, parts, document, styles = _case(tmp_path)
    del parts["word/styles.xml"]
    parts["word/nested/styles-alt.xml"] = etree.tostring(styles)
    rels = etree.fromstring(parts["word/_rels/document.xml.rels"])
    for rel in rels:
        if rel.get("Type", "").endswith("/styles"):
            rel.set("Target", target)
    parts["word/_rels/document.xml.rels"] = etree.tostring(rels)
    types = etree.fromstring(parts["[Content_Types].xml"])
    for item in types:
        if item.get("PartName") == "/word/styles.xml":
            item.set("PartName", "/word/nested/styles-alt.xml")
    parts["[Content_Types].xml"] = etree.tostring(types)
    changed = write_parts(parts)
    assert compiler.verify(source, changed).ok
    assert inspect_docx_bytes(changed).headings == 1


def test_conflicting_builtin_heading_does_not_verify_as_plain_body(tmp_path):
    compiler, source, parts, document, styles = _case(tmp_path, "Body.")
    paragraph = document.find(f"{qn('w:body')}/{qn('w:p')}")
    properties = paragraph.find(qn("w:pPr"))
    properties.find(qn("w:pStyle")).set(qn("w:val"), "Heading1")
    get_or_add(properties, "w:outlineLvl").set(qn("w:val"), "9")
    changed = _write(parts, document, styles)
    result = compiler.verify(source, changed)
    assert {"VERIFY303", "VERIFY304"} <= {finding.code for finding in result.findings}
    assert inspect_docx_bytes(changed).headings == 1


def test_heading_like_style_id_is_not_a_builtin_heading(tmp_path):
    compiler, source, parts, document, styles = _case(tmp_path, "Body.")
    style = etree.SubElement(
        styles, qn("w:style"), {qn("w:type"): "paragraph", qn("w:styleId"): "HeadingCustom"}
    )
    etree.SubElement(style, qn("w:name"), {qn("w:val"): "Company body"})
    paragraph = document.find(f"{qn('w:body')}/{qn('w:p')}")
    paragraph.find(f"{qn('w:pPr')}/{qn('w:pStyle')}").set(qn("w:val"), "HeadingCustom")
    changed = _write(parts, document, styles)
    assert compiler.verify(source, changed).ok
    assert inspect_docx_bytes(changed).headings == 0


@pytest.mark.parametrize("defaults", ["style", "document"])
def test_default_paragraph_and_document_outline_levels_are_read(tmp_path, defaults):
    compiler, source, parts, document, styles = _case(tmp_path, "## Findings")
    paragraph = document.find(f"{qn('w:body')}/{qn('w:p')}")
    properties = paragraph.find(qn("w:pPr"))
    properties.remove(properties.find(qn("w:pStyle")))
    if defaults == "style":
        owner = _style(styles, "Normal")
    else:
        owner = styles.find(f"{qn('w:docDefaults')}/{qn('w:pPrDefault')}")
    get_or_add(get_or_add(owner, "w:pPr"), "w:outlineLvl").set(qn("w:val"), "1")
    changed = _write(parts, document, styles)
    assert compiler.verify(source, changed).ok
    assert inspect_docx_bytes(changed).headings == 1


@pytest.mark.parametrize("problem", ["missing", "cycle", "invalid", "out-of-range"])
def test_unreadable_used_style_hierarchies_report_incomplete_coverage(tmp_path, problem):
    compiler, source, parts, document, styles = _case(tmp_path)
    style = _style(styles, "MDHeading2")
    properties = style.find(qn("w:pPr"))
    outline = properties.find(qn("w:outlineLvl"))
    if problem in {"missing", "cycle"}:
        properties.remove(outline)
        style.find(qn("w:basedOn")).set(
            qn("w:val"), "Absent" if problem == "missing" else "MDHeading2"
        )
    else:
        outline.set(qn("w:val"), "invalid" if problem == "invalid" else "10")
    changed = _write(parts, document, styles)
    result = compiler.verify(source, changed)
    assert not result.ok
    assert {"VERIFY303", "VERIFY304"} <= {f.code for f in result.findings}
    assert any(f.code == "VERIFY303" and f.part == "word/document.xml" for f in result.findings)
    assert any(f.code == "VERIFY304" and f.part == "word/styles.xml" for f in result.findings)


def test_outline_reading_does_not_change_the_document_package(tmp_path):
    from mddocx.ooxml.style_reader import ParagraphStyleReader

    _, _, parts, document, styles = _case(tmp_path)
    roots = {
        name: etree.fromstring(blob)
        for name, blob in parts.items()
        if name.endswith((".xml", ".rels"))
    }
    before = {name: etree.tostring(root) for name, root in roots.items()}
    reader = ParagraphStyleReader(roots)
    paragraphs = roots["word/document.xml"].iter(qn("w:p"))
    assert [reader.outline_level(p) for p in paragraphs] == [1, None]
    assert not reader.issues
    assert {name: etree.tostring(root) for name, root in roots.items()} == before


def test_external_styles_report_incomplete_without_fetching_resources(tmp_path, monkeypatch):
    import socket

    def no_network(*args, **kwargs):
        raise AssertionError("Offline heading verification must not open a connection")

    compiler, source, parts, document, styles = _case(tmp_path)
    rels = etree.fromstring(parts["word/_rels/document.xml.rels"])
    for rel in rels:
        if rel.get("Type", "").endswith("/styles"):
            rel.set("TargetMode", "External")
            rel.set("Target", "https://example.org/styles.xml")
    parts["word/_rels/document.xml.rels"] = etree.tostring(rels)
    monkeypatch.setattr(socket, "create_connection", no_network)
    result = compiler.verify(source, write_parts(parts))
    assert any(
        f.code == "VERIFY304"
        and f.part == "word/_rels/document.xml.rels"
        and "External Word styles" in f.message
        for f in result.findings
    )


@pytest.mark.parametrize("duplicate", ["relationship", "style"])
def test_ambiguous_used_styles_cannot_verify_as_a_full_match(tmp_path, duplicate):
    from copy import deepcopy

    compiler, source, parts, document, styles = _case(tmp_path)
    if duplicate == "relationship":
        rels = etree.fromstring(parts["word/_rels/document.xml.rels"])
        relation = next(rel for rel in rels if rel.get("Type", "").endswith("/styles"))
        copied = deepcopy(relation)
        copied.set("Id", "rIdExtraStyles")
        rels.append(copied)
        parts["word/_rels/document.xml.rels"] = etree.tostring(rels)
    else:
        styles.append(deepcopy(_style(styles, "MDHeading2")))
    result = compiler.verify(source, _write(parts, document, styles))
    assert not result.ok
    expected_part = (
        "word/_rels/document.xml.rels" if duplicate == "relationship" else "word/styles.xml"
    )
    assert any(
        f.code == "VERIFY304" and f.part == expected_part and "ambiguous" in f.message
        for f in result.findings
    )


def test_custom_template_heading_no_longer_has_a_false_content_difference(tmp_path):
    from docx import Document
    from docx.enum.style import WD_STYLE_TYPE
    from mddocx import RenderConfig

    template = Document()
    template.styles.add_style("Company Section", WD_STYLE_TYPE.PARAGRAPH)
    path = tmp_path / "company.docx"
    template.save(path)
    config = RenderConfig(template=path)
    config.style_map.mapping["MD Heading 2"] = "Company Section"
    source = tmp_path / "report.md"
    source.write_text("## Findings\n\nBody.", encoding="utf-8")
    compiler = Compiler(config)
    blob = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    result = compiler.verify(source, blob)
    assert not result.ok
    assert {finding.code for finding in result.findings} == {"VERIFY304"}
    assert inspect_docx_bytes(blob).headings == 1
