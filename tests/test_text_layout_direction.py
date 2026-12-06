from io import BytesIO

from docx import Document
from docx.oxml.ns import qn
import pytest

from mddocx import Compiler, RenderConfig


SOURCES = {
    "structured": '```layout-table\nrows:\n  - ["مرحبا", "English"]\n```',
    "ruled": "```text\nمرحبا | East | West\n----------\n4 | Alice | Bob\n----------\n3 | Common | Carol\n```",
    "form": "```form\nName: مرحبا ┌────┐\nFather: English │ photo │\nMother: Example └────┘\nReligion: Example\nJob: Example\nمرحبا | Present\nVillage: A | Village: B\nDistrict: A | District: B\n... مرحبا\n```",
}


@pytest.mark.parametrize("kind", SOURCES)
@pytest.mark.parametrize("mode", ["force", "auto", "off"])
def test_text_layout_applies_direction_to_all_text_paragraphs_without_losing_alignment(kind, mode):
    result = Compiler(RenderConfig(rtl=mode)).compile_string(SOURCES[kind])
    document = Document(BytesIO(result.output_bytes))
    assert document.tables
    checked = 0
    for paragraph in document.element.iter(qn("w:p")):
        text = "".join(node.text or "" for node in paragraph.iter(qn("w:t")))
        if not text:
            continue
        checked += 1
        bidi = paragraph.find(qn("w:pPr") + "/" + qn("w:bidi"))
        assert (bidi is not None) is (mode == "force" or mode == "auto" and "مرحبا" in text)
        if kind in {"structured", "ruled"}:
            assert paragraph.find(qn("w:pPr") + "/" + qn("w:jc")).get(qn("w:val")) == "center"
        if text.startswith("..."):
            assert paragraph.find(qn("w:pPr") + "/" + qn("w:jc")).get(qn("w:val")) == "right"
    assert checked >= 2
