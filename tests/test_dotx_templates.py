from io import BytesIO
import json

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.opc.constants import CONTENT_TYPE as CT
from docx.oxml.ns import qn
from docx.shared import Mm
from lxml import etree
from PIL import Image
import pytest

from mddocx import Compiler, RenderConfig, build_project, render_many
from mddocx.cli import main
from mddocx.diagnostics import MddocxError
from mddocx.ooxml.fields import add_bookmark
from mddocx.ooxml.package import CONTENT_TYPES_PART, read_parts, write_parts
from mddocx.template_inspection import inspect_template
from mddocx.validation import validated_docx_parts

DOTX_MAIN = "application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml"


def _set_main_type(blob, content_type):
    parts = read_parts(blob)
    root = etree.fromstring(parts[CONTENT_TYPES_PART])
    for item in root:
        if item.get("PartName") == "/word/document.xml":
            item.set("ContentType", content_type)
    parts[CONTENT_TYPES_PART] = etree.tostring(root)
    return write_parts(parts)


def _template(tmp_path, suffix=".dotx"):
    image = tmp_path / "company.png"
    Image.new("RGB", (40, 10), "blue").save(image)
    word = Document()
    style = word.styles.add_style("Company Body", WD_STYLE_TYPE.PARAGRAPH)
    style.font.name = "Georgia"
    word.add_paragraph("Company masthead", style)
    section = word.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    header = section.header.paragraphs[0]
    header.add_run("Company header")
    header.add_run().add_picture(str(image), width=Mm(20))
    add_bookmark(header, "results", 42)
    section.footer.paragraphs[0].text = "Company footer"
    buffer = BytesIO()
    word.save(buffer)
    blob = buffer.getvalue()
    if suffix.lower() == ".dotx":
        blob = _set_main_type(blob, DOTX_MAIN)
    target = tmp_path / ("company" + suffix)
    target.write_bytes(blob)
    return target


@pytest.mark.parametrize("suffix", [".docx", ".dotx", ".DOTX"])
@pytest.mark.parametrize("validate_output", [False, True])
def test_templates_preserve_native_content_and_publish_document_type(
    tmp_path, suffix, validate_output
):
    template = _template(tmp_path, suffix)
    original = template.read_bytes()
    config = RenderConfig(template=template)
    config.validation.validate_output = validate_output
    config.style_map.mapping["MD Normal"] = "Company Body"
    source = tmp_path / "report.md"
    source.write_text(
        "# Results\n\nBody text.\n\n| Value | Formula |\n| --- | --- |\n"
        "| A | $\\frac{x^2}{1+y}$ |\n\n![Plot](company.png)\n",
        encoding="utf-8",
    )
    result = Compiler(config).compile_file(source, source.with_suffix(".docx"))
    roots = validated_docx_parts(result.output_bytes, RenderConfig().validation)
    actual = Document(BytesIO(result.output_bytes))
    body = next(p for p in actual.paragraphs if p.text == "Body text.")
    assert body.style.name == "Company Body" and body.style.font.name == "Georgia"
    assert body.runs[0].font.name is None
    assert "Company masthead" in [p.text for p in actual.paragraphs]
    assert actual.sections[0].header.paragraphs[0].text == "Company header"
    assert actual.sections[0].footer.paragraphs[0].text == "Company footer"
    assert len(actual.tables) == 1 and len(actual.inline_shapes) == 1
    assert len(list(roots["word/document.xml"].iter(qn("m:oMath")))) == 1
    assert any(
        root.tag == qn("w:hdr") and list(root.iter(qn("w:drawing"))) for root in roots.values()
    )
    bookmarks = {
        node.get(qn("w:name"))
        for root in roots.values()
        for node in root.iter(qn("w:bookmarkStart"))
    }
    assert {"results", "results_2"} <= bookmarks
    assert actual.part.content_type == CT.WML_DOCUMENT_MAIN
    assert template.read_bytes() == original


def test_dotx_inspection_and_cli_conversion_use_the_same_template(tmp_path, capsys):
    template = _template(tmp_path)
    original = template.read_bytes()
    report = inspect_template(template)
    assert report.page_sizes == ["A4 portrait"]
    assert report.header_text == ["Company header"] and report.footer_text == ["Company footer"]
    assert main(["template", "inspect", str(template), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["header_text"] == report.header_text
    source = tmp_path / "report.md"
    source.write_text("Body.", encoding="utf-8")
    output = tmp_path / "report.docx"
    assert main([str(source), "--template", str(template), "-o", str(output), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "ok"
    assert Document(output).part.content_type == CT.WML_DOCUMENT_MAIN
    assert template.read_bytes() == original


@pytest.mark.parametrize("validate_output", [False, True])
def test_template_macro_policy_is_enforced_even_when_output_validation_is_disabled(
    tmp_path, validate_output
):
    template = _template(tmp_path)
    parts = read_parts(template.read_bytes())
    parts["word/vbaProject.bin"] = b"blocked macro payload"
    template.write_bytes(write_parts(parts))
    config = RenderConfig(template=template)
    config.validation.validate_output = validate_output
    with pytest.raises(MddocxError, match="DOCX408"):
        Compiler(config).compile_string("Body.")
    with pytest.raises(MddocxError, match="DOCX408"):
        inspect_template(template)


def test_template_package_limits_are_enforced_without_output_validation(tmp_path):
    template = _template(tmp_path)
    config = RenderConfig(template=template)
    config.validation.validate_output = False
    config.validation.max_total_uncompressed_size = 1
    with pytest.raises(MddocxError, match="DOCX407"):
        Compiler(config).compile_string("Body.")


def test_dotx_template_cannot_be_overwritten_by_conversion(tmp_path):
    template = _template(tmp_path)
    original = template.read_bytes()
    source = tmp_path / "report.md"
    source.write_text("Body.", encoding="utf-8")
    with pytest.raises(MddocxError, match="OUTPUT401"):
        Compiler(RenderConfig(template=template)).compile_file(source, template)
    assert template.read_bytes() == original


def test_dotx_serial_and_parallel_batches_match_without_mutating_template(tmp_path):
    template = _template(tmp_path)
    original = template.read_bytes()
    sources = [tmp_path / "first.md", tmp_path / "second.md"]
    for index, source in enumerate(sources):
        source.write_text(f"# Report\n\n$x^{index + 1}$", encoding="utf-8")
    config = RenderConfig(template=template)
    config.reproducibility.enabled = True
    serial = render_many(sources, tmp_path / "serial", config=config)
    parallel = render_many(sources, tmp_path / "parallel", config=config, jobs=2)
    assert [item.input_path for item in serial] == [item.input_path for item in parallel]
    assert all(item.ok for item in [*serial, *parallel])
    assert [item.output_path.read_bytes() for item in serial] == [
        item.output_path.read_bytes() for item in parallel
    ]
    assert template.read_bytes() == original


def test_dotx_project_cache_tracks_template_and_preserves_previous_output_on_failure(tmp_path):
    template = _template(tmp_path)
    (tmp_path / "main.md").write_text("Body.", encoding="utf-8")
    manifest = tmp_path / "mddocx.yml"
    manifest.write_text(
        "version: 1\nsources: [main.md]\nrender:\n  template: company.dotx\n", encoding="utf-8"
    )
    first = build_project(manifest)
    assert first.built and template.resolve() in first.dependencies
    assert build_project(manifest).skipped
    original_output = first.output_path.read_bytes()
    template.write_bytes(b"broken template")
    with pytest.raises(MddocxError, match="DOCX401"):
        build_project(manifest)
    assert first.output_path.read_bytes() == original_output


def test_unknown_template_main_type_is_not_rewritten_as_a_document(tmp_path):
    template = _template(tmp_path)
    template.write_bytes(_set_main_type(template.read_bytes(), "application/octet-stream"))
    with pytest.raises(MddocxError, match="DOCX301"):
        Compiler(RenderConfig(template=template)).compile_string("Body.")


def test_render_uses_the_validated_template_snapshot_when_the_file_changes(tmp_path, monkeypatch):
    import mddocx.templates as templates

    template = _template(tmp_path, ".docx")
    validate = templates.validated_docx_parts

    def validate_then_replace(blob, config):
        roots = validate(blob, config)
        template.write_bytes(b"changed after validation")
        return roots

    monkeypatch.setattr(templates, "validated_docx_parts", validate_then_replace)
    result = Compiler(RenderConfig(template=template)).compile_string("Body.")
    word = Document(BytesIO(result.output_bytes))
    assert "Company masthead" in [paragraph.text for paragraph in word.paragraphs]
    assert word.sections[0].header.paragraphs[0].text == "Company header"
