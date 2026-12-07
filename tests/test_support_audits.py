from io import BytesIO

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from lxml import etree
from PIL import Image
import pytest

from mddocx import (
    Compiler,
    NotesConfig,
    RenderConfig,
    audit_docx_accessibility_bytes,
    inspect_docx_bytes,
)
from mddocx.config import ValidationConfig
from mddocx.diagnostics import MddocxError
from mddocx.ooxml.package import read_parts, write_parts, DOCUMENT_RELS_PART
from mddocx.templates import load_template
from mddocx.validation import validated_docx_parts


@pytest.mark.parametrize(
    "damage",
    ["mismatch", "duplicate_definition", "duplicate_reference", "missing_id", "malformed_id"],
)
def test_comment_identity_errors_cannot_pass_inspection_or_template_validation(tmp_path, damage):
    parts = read_parts(Compiler().compile_string("First {>>one<<}. Second {>>two<<}.").output_bytes)
    document = etree.fromstring(parts["word/document.xml"])
    definitions = etree.fromstring(parts["word/comments.xml"])
    references = list(document.iter(qn("w:commentReference")))
    if damage == "mismatch":
        definitions[0].set(qn("w:id"), "99")
    elif damage == "duplicate_definition":
        definitions[1].set(qn("w:id"), definitions[0].get(qn("w:id")))
    elif damage == "duplicate_reference":
        references[1].set(qn("w:id"), references[0].get(qn("w:id")))
    elif damage == "missing_id":
        definitions[0].attrib.pop(qn("w:id"))
    else:
        references[0].set(qn("w:id"), "not-a-number")
    parts["word/document.xml"] = etree.tostring(document)
    parts["word/comments.xml"] = etree.tostring(definitions)
    blob = write_parts(parts)
    report = inspect_docx_bytes(blob)
    assert report.comment_references == report.comment_definitions == 2
    assert report.comment_identity_issues and not report.ok
    with pytest.raises(MddocxError, match="DOCX417"):
        validated_docx_parts(blob, ValidationConfig())
    template = tmp_path / "comments.docx"
    template.write_bytes(blob)
    with pytest.raises(MddocxError, match="DOCX417"):
        load_template(template)


def test_equivalent_decimal_comment_ids_and_documents_without_comments_remain_valid():
    parts = read_parts(Compiler().compile_string("One {>>note<<}.").output_bytes)
    definitions = etree.fromstring(parts["word/comments.xml"])
    definitions[0].set(qn("w:id"), "01")
    parts["word/comments.xml"] = etree.tostring(definitions)
    assert inspect_docx_bytes(write_parts(parts)).ok
    assert inspect_docx_bytes(Compiler().compile_string("No comments.").output_bytes).ok


def _bytes(document):
    stream = BytesIO()
    document.save(stream)
    return stream.getvalue()


def test_accessibility_reads_custom_inherited_and_direct_outline_hierarchy():
    document = Document()
    for level in (1, 3):
        style = document.styles.add_style(f"Custom Section {level}", WD_STYLE_TYPE.PARAGRAPH)
        style.base_style = document.styles[f"Heading {level}"]
        document.add_paragraph(f"Section {level}", style=style)
    paragraph = document.add_paragraph("Direct section level 5")
    outline = OxmlElement("w:outlineLvl")
    outline.set(qn("w:val"), "4")
    paragraph._p.get_or_add_pPr().append(outline)
    audit = audit_docx_accessibility_bytes(_bytes(document))
    assert audit.headings == 3 and audit.heading_level_jumps == 2
    assert any(item.code == "A11Y301" and item.count == 2 for item in audit.findings)
    assert not any(item.code == "A11Y302" for item in audit.findings)


@pytest.mark.parametrize("story", ["header", "footer"])
def test_accessibility_checks_images_and_empty_links_in_secondary_stories(tmp_path, story):
    from docx.opc.constants import RELATIONSHIP_TYPE

    image = tmp_path / "pixel.png"
    Image.new("RGB", (8, 8), "blue").save(image)
    document = Document()
    paragraph = getattr(document.sections[0], story).paragraphs[0]
    picture = paragraph.add_run().add_picture(str(image))
    picture._inline.docPr.set("descr", "")
    link = OxmlElement("w:hyperlink")
    link.set(
        qn("r:id"),
        paragraph.part.relate_to(
            "https://example.test", RELATIONSHIP_TYPE.HYPERLINK, is_external=True
        ),
    )
    paragraph._p.append(link)
    audit = audit_docx_accessibility_bytes(_bytes(document))
    assert audit.images == audit.images_missing_alt == audit.empty_hyperlinks == 1
    assert not audit.passes("high")


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_accessibility_finds_images_in_relationship_bound_renamed_notes(tmp_path, kind):
    image = tmp_path / "pixel.png"
    Image.new("RGB", (8, 8), "blue").save(image)
    config = RenderConfig(base_dir=tmp_path, notes=NotesConfig(style=kind))
    blob = Compiler(config).compile_string("Main[^n]\n\n[^n]: ![](pixel.png)").output_bytes
    parts = read_parts(blob)
    old = f"word/{kind}s.xml"
    new = f"word/retained-{kind}s.xml"
    note = etree.fromstring(parts.pop(old))
    for picture in note.iter(
        "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}docPr"
    ):
        picture.set("descr", "")
    parts[new] = etree.tostring(note)
    relationships = etree.fromstring(parts[DOCUMENT_RELS_PART])
    next(item for item in relationships if item.get("Type", "").endswith("/" + kind + "s")).set(
        "Target", new.removeprefix("word/")
    )
    parts[DOCUMENT_RELS_PART] = etree.tostring(relationships)
    old_rels = f"word/_rels/{kind}s.xml.rels"
    if old_rels in parts:
        parts[f"word/_rels/retained-{kind}s.xml.rels"] = parts.pop(old_rels)
    audit = audit_docx_accessibility_bytes(write_parts(parts))
    assert audit.images == audit.images_missing_alt == 1
    assert not audit.passes("high")
