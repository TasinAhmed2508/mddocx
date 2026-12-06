from io import BytesIO

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from lxml import etree
import pytest

from mddocx import Compiler, inspect_docx_bytes
from mddocx.config import ValidationConfig
from mddocx.diagnostics import MddocxError
from mddocx.ooxml.numbering import NumberingEngine
from mddocx.ooxml.package import read_parts, write_parts
from mddocx.validation import validate_docx_package


def test_mixed_heading_and_list_schemes_keep_numbering_root_schema_order():
    document = Document()
    root = document.part.numbering_part.element
    cleanup = OxmlElement("w:numIdMacAtCleanup")
    cleanup.set(qn("w:val"), "999")
    root.append(cleanup)
    engine = NumberingEngine(document)
    for kind in ("bullet", "heading", "decimal", "heading", "bullet"):
        if kind == "heading":
            number = engine.create_heading_scheme()
        else:
            number = engine.create(kind)
        engine.apply(document.add_paragraph(kind), number, 0)
    names = [etree.QName(node).localname for node in root]
    ranks = {"numPicBullet": 0, "abstractNum": 1, "num": 2, "numIdMacAtCleanup": 3}
    assert [ranks[name] for name in names] == sorted(ranks[name] for name in names)
    assert names[-1] == "numIdMacAtCleanup"
    stream = BytesIO()
    document.save(stream)
    assert inspect_docx_bytes(stream.getvalue()).schema_order_violations == []


def test_numbering_schema_order_rejects_abstract_definition_after_number_instance():
    blob = Compiler().compile_string("- Parent\n\n  7. Nested\n").output_bytes
    parts = read_parts(blob)
    numbering = etree.fromstring(parts["word/numbering.xml"])
    abstract = numbering.findall(qn("w:abstractNum"))[-1]
    numbering.remove(abstract)
    numbering.append(abstract)
    parts["word/numbering.xml"] = etree.tostring(numbering)
    broken = write_parts(parts)
    issues = inspect_docx_bytes(broken).schema_order_violations
    assert any("w:numbering" in issue and "w:abstractNum" in issue for issue in issues)
    with pytest.raises(MddocxError) as error:
        validate_docx_package(broken, ValidationConfig())
    assert error.value.diagnostic.code == "DOCX422"
