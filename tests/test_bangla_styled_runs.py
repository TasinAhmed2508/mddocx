from io import BytesIO
import json

from docx import Document
import pytest

from mddocx import Compiler, RenderConfig
from mddocx.ooxml import bangla
from mddocx.ooxml.fields import add_internal_hyperlink, add_bookmark
from mddocx.validation import validate_docx_package
from mddocx.config import ValidationConfig


@pytest.mark.parametrize("font", ["SutonnyMJ", "Nirmala UI"])
def test_bangla_font_pass_preserves_styled_runs_without_direct_font_properties(monkeypatch, font):
    monkeypatch.setattr(bangla, "is_font_installed", lambda _: True)
    word = Document()
    paragraphs = [
        word.add_paragraph(),
        word.sections[0].header.paragraphs[0],
        word.sections[0].footer.paragraphs[0],
    ]
    for paragraph in paragraphs:
        run = paragraph.add_run("বাংলা English")
        run.bold = True
        run.italic = True
        run.underline = True
        assert run.font.name is None
    link_paragraph = word.add_paragraph()
    add_internal_hyperlink(link_paragraph, "বাংলা English", "target")
    add_bookmark(word.add_paragraph("Target"), "target", 1)
    stream = BytesIO()
    word.save(stream)
    output = bangla.apply_bangla_font(stream.getvalue(), font)
    validate_docx_package(output, ValidationConfig())
    actual = Document(BytesIO(output))
    paragraphs = [
        actual.paragraphs[0],
        actual.sections[0].header.paragraphs[0],
        actual.sections[0].footer.paragraphs[0],
    ]
    for paragraph in paragraphs:
        assert _text(paragraph.runs, font) == "বাংলা English"
        assert all(run.bold and run.italic and run.underline for run in paragraph.runs)
    link = actual.paragraphs[1].hyperlinks[0]
    assert link.fragment == "target" and _text(link.runs, font) == "বাংলা English"
    assert all(run.underline for run in link.runs)


def _text(runs, font):
    bangla_runs = [run for run in runs if run.font.name == font]
    assert bangla_runs
    assert all(run.font.name != "SutonnyMJ" for run in runs if "English" in run.text)
    return "".join(
        bangla.decode_bijoy(run.text) if run.font.name == "SutonnyMJ" else run.text for run in runs
    )


@pytest.mark.parametrize("font", [None, "SutonnyMJ", "Nirmala UI"])
def test_bangla_citation_hyperlinks_compile_and_verify_with_effective_font(
    tmp_path, monkeypatch, font
):
    monkeypatch.setattr(bangla, "is_font_installed", lambda _: True)
    bibliography = tmp_path / "refs.json"
    bibliography.write_text(
        json.dumps(
            [
                {
                    "id": "org",
                    "title": "Research",
                    "author": [{"literal": "বাংলাদেশ গবেষণা সংস্থা"}],
                    "issued": {"date-parts": [[2020]]},
                }
            ]
        ),
        encoding="utf-8",
    )
    config = RenderConfig()
    config.fonts.bengali = font
    config.citations.bibliography = bibliography
    config.citations.auto_bibliography = True
    compiler = Compiler(config)
    source = tmp_path / "main.md"
    source.write_text("Read [@org].", encoding="utf-8")
    result = compiler.compile_file(source, source.with_suffix(".docx"))
    word = Document(BytesIO(result.output_bytes))
    link = word.paragraphs[0].hyperlinks[0]
    expected = "(বাংলাদেশ গবেষণা সংস্থা, 2020)"
    assert (_text(link.runs, font) if font else link.text) == expected
    verification = compiler.verify(source, result.output_bytes)
    assert verification.ok, verification.to_json()
