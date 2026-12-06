from io import BytesIO

from docx.oxml.ns import qn
from lxml import etree
from openpyxl import load_workbook
import pytest

from mddocx import Compiler, RenderConfig, inspect_docx_bytes
from mddocx.ooxml.charts import ChartEntry, inject_charts
from mddocx.ooxml.comments import COMMENT_CT, COMMENT_REL
from mddocx.ooxml.package import DOCUMENT_RELS_PART, read_parts, write_parts


def _chart(title, value):
    return f"~~~chart\ntype: column\ntitle: {title}\ncategories: [A]\nseries: {{Count: [{value}]}}\n~~~\n"


def test_new_template_chart_preserves_old_chart_workbook_and_relationships(tmp_path):
    old = Compiler().compile_string(_chart("Retained chart", 7)).output_bytes
    template = tmp_path / "chart.docx"
    template.write_bytes(old)
    result = Compiler(RenderConfig(template=template)).compile_string(_chart("New chart", 99))
    before, after = read_parts(old), read_parts(result.output_bytes)
    retained = [name for name in before if name.startswith(("word/charts/", "word/embeddings/"))]
    assert retained
    assert all(after[name] == before[name] for name in retained)
    old_relationships = etree.fromstring(before[DOCUMENT_RELS_PART])
    relationships = etree.fromstring(after[DOCUMENT_RELS_PART])
    chart_rels = [node for node in relationships if node.get("Type", "").endswith("/chart")]
    assert len(chart_rels) == 2
    assert len({node.get("Target") for node in chart_rels}) == 2
    for node in old_relationships:
        if node.get("Type", "").endswith("/chart"):
            assert any(dict(other.attrib) == dict(node.attrib) for other in chart_rels)
    assert [
        load_workbook(
            BytesIO(after[f"word/embeddings/Microsoft_Excel_Worksheet{i}.xlsx"]), read_only=True
        )
        .active.cell(2, 2)
        .value
        for i in (1, 2)
    ] == [7, 99]
    body = etree.fromstring(after["word/document.xml"])
    bindings = body.xpath("//*[local-name()='chart']/@*[local-name()='id']")
    assert set(bindings) == {node.get("Id") for node in chart_rels}


@pytest.mark.parametrize(
    "occupied",
    [
        "word/charts/chart1.xml",
        "word/charts/_rels/chart1.xml.rels",
        "word/embeddings/Microsoft_Excel_Worksheet1.xlsx",
    ],
)
def test_chart_allocator_reserves_each_existing_part_kind(occupied):
    from docx import Document

    document = Document()
    document.add_paragraph("NEW_CHART")
    stream = BytesIO()
    document.save(stream)
    parts = read_parts(stream.getvalue())
    parts[occupied] = b"retained package bytes"
    result = inject_charts(
        write_parts(parts), [ChartEntry("NEW_CHART", "column", "New", ["A"], [("N", [9])])]
    )
    after = read_parts(result)
    assert after[occupied] == parts[occupied]
    assert "word/charts/chart2.xml" in after
    assert "word/embeddings/Microsoft_Excel_Worksheet2.xlsx" in after


@pytest.mark.parametrize("custom_part", [False, True])
def test_new_comments_preserve_template_definition_and_allocate_unused_id(tmp_path, custom_part):
    old = Compiler().compile_string("Original {>>old review note<<} text.").output_bytes
    parts = read_parts(old)
    body = etree.fromstring(parts["word/document.xml"])
    for tag in ("commentReference", "commentRangeStart", "commentRangeEnd"):
        for node in body.iter(qn("w:" + tag)):
            node.set(qn("w:id"), "41")
    parts["word/document.xml"] = etree.tostring(body)
    root = etree.fromstring(parts.pop("word/comments.xml"))
    original = root[0]
    original.set(qn("w:id"), "41")
    original.set(qn("w:author"), "Template Reviewer")
    old_definition = etree.tostring(original)
    part = "word/review/retained-comments.xml" if custom_part else "word/comments.xml"
    parts[part] = etree.tostring(root)
    relationships = etree.fromstring(parts[DOCUMENT_RELS_PART])
    comment_rel = next(node for node in relationships if node.get("Type") == COMMENT_REL)
    comment_rel.set("Target", part.removeprefix("word/"))
    old_rel = dict(comment_rel.attrib)
    parts[DOCUMENT_RELS_PART] = etree.tostring(relationships)
    types = etree.fromstring(parts["[Content_Types].xml"])
    next(node for node in types if node.get("ContentType") == COMMENT_CT).set(
        "PartName", "/" + part
    )
    parts["[Content_Types].xml"] = etree.tostring(types)
    template = tmp_path / "comments.docx"
    template.write_bytes(write_parts(parts))
    result = Compiler(RenderConfig(template=template)).compile_string(
        "Added {>>new review note<<} text."
    )
    after = read_parts(result.output_bytes)
    definitions = etree.fromstring(after[part])
    assert etree.tostring(definitions[0]) == old_definition
    assert [(node.get(qn("w:id")), "".join(node.itertext())) for node in definitions] == [
        ("41", "old review note"),
        ("42", "new review note"),
    ]
    assert [
        node.get(qn("w:id"))
        for node in etree.fromstring(after["word/document.xml"]).iter(qn("w:commentReference"))
    ] == ["41", "42"]
    assert any(dict(node.attrib) == old_rel for node in etree.fromstring(after[DOCUMENT_RELS_PART]))
    if custom_part:
        assert "word/comments.xml" not in after


@pytest.mark.parametrize("damage", ["missing", "duplicate", "malformed"])
def test_relationship_bound_comment_inspection_retains_invalid_package_checks(damage):
    blob = Compiler().compile_string("Original {>>old review note<<} text.").output_bytes
    parts = read_parts(blob)
    part = "word/review/comments.xml"
    definitions = parts.pop("word/comments.xml")
    relationships = etree.fromstring(parts[DOCUMENT_RELS_PART])
    next(node for node in relationships if node.get("Type") == COMMENT_REL).set(
        "Target", "review/comments.xml"
    )
    parts[DOCUMENT_RELS_PART] = etree.tostring(relationships)
    if damage == "missing":
        parts[part] = definitions.replace(b"old review note", b"orphan note")
        root = etree.fromstring(parts[part])
        root.remove(root[0])
        parts[part] = etree.tostring(root)
    elif damage == "duplicate":
        from copy import deepcopy

        root = etree.fromstring(definitions)
        root.append(deepcopy(root[0]))
        parts[part] = etree.tostring(root)
    else:
        parts[part] = b"<invalid"
    inspection = inspect_docx_bytes(write_parts(parts))
    assert not inspection.ok
    if damage == "malformed":
        assert part in inspection.invalid_xml_parts
    else:
        assert inspection.comment_references == 1
        assert inspection.comment_definitions == (2 if damage == "duplicate" else 0)


def test_document_without_comments_still_passes_inspection():
    inspection = inspect_docx_bytes(Compiler().compile_string("Ordinary text.").output_bytes)
    assert inspection.ok
    assert inspection.comment_references == inspection.comment_definitions == 0
