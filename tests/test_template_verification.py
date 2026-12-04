from io import BytesIO
from copy import deepcopy
import json

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm
from PIL import Image
from lxml import etree
import pytest

from mddocx import Compiler, RenderConfig, build_project, inspect_docx_bytes
from mddocx.diagnostics import MddocxError
from mddocx.validation import validate_docx_package
from mddocx.cli import _parser_verify, build_parser, main
from mddocx.ooxml.fields import add_bookmark, add_field, add_hyperlink
from mddocx.ooxml.notes import FOOTNOTE, ENDNOTE, append_note, append_note_reference, open_note_part
from mddocx.ooxml.package import read_parts, write_parts
from mddocx.render.renderer import DocxRenderer


def _case(tmp_path, *, note_style="footnote", multiple=False, bengali=None):
    logo = tmp_path / "logo.png"
    Image.new("RGB", (16, 10), "navy").save(logo)
    template = Document()
    paragraph = template.add_paragraph("Retained template introduction বাংলা.")
    add_bookmark(paragraph, "report", 20)
    template.add_table(1, 2).rows[0].cells[0].text = "Retained table"
    template.paragraphs[0].add_run().add_picture(str(logo), width=Mm(8))
    header = template.sections[0].header
    header.paragraphs[0].text = "Company header "
    add_hyperlink(header.paragraphs[0], "Policy", "https://example.org/policy")
    header.paragraphs[0].add_run().add_picture(str(logo), width=Mm(8))
    add_bookmark(header.paragraphs[0], "report_2", 21)
    header.add_table(1, 1, Mm(50)).cell(0, 0).text = "Company table"
    template.sections[0].footer.paragraphs[0].text = "Company footer"
    spec = FOOTNOTE if note_style == "footnote" else ENDNOTE
    part = open_note_part(template.part, spec)
    append_note_reference(template.add_paragraph("Original note."), 7, spec)
    note = append_note(part, 7, spec)
    note.add_run("Retained note বাংলা.")
    add_bookmark(note, "original_note", 22)
    if multiple:
        template.add_section(WD_SECTION.CONTINUOUS)
    path = tmp_path / "company.docx"
    template.save(path)
    config = RenderConfig(template=path)
    config.fonts.bengali = bengali
    config.notes.style = note_style
    source = tmp_path / "report.md"
    source.write_text(
        "# Report {#report}\n\nSource text বাংলা with $x^2$ and a note.[^new]\n\n"
        "<!-- sectionbreak orientation=landscape -->\n\n"
        "See [report](#report).\n\n[^new]: New note with $y^2$.",
        encoding="utf-8",
    )
    compiler = Compiler(config)
    output = compiler.compile_file(source, source.with_suffix(".docx"))
    return compiler, source, output.output_bytes, path


@pytest.mark.parametrize("note_style", ["footnote", "endnote"])
@pytest.mark.parametrize("multiple", [False, True])
@pytest.mark.parametrize("bengali", [None, "SutonnyMJ"])
def test_retained_template_body_stories_notes_and_names_verify_without_rendering(
    tmp_path, monkeypatch, note_style, multiple, bengali
):
    compiler, source, output, path = _case(
        tmp_path, note_style=note_style, multiple=multiple, bengali=bengali
    )
    original = path.read_bytes()
    config_before = repr(compiler.config)

    def forbidden(*args, **kwargs):
        raise AssertionError("Verification must not render or fetch resources")

    monkeypatch.setattr(DocxRenderer, "render", forbidden)
    monkeypatch.setattr("urllib.request.OpenerDirector.open", forbidden)
    result = compiler.verify(source, output)
    assert result.ok, result.to_json()
    assert result.checked_units >= 6
    assert path.read_bytes() == original
    assert repr(compiler.config) == config_before
    parts = read_parts(output)
    body = etree.fromstring(parts["word/document.xml"])
    names = {node.get(qn("w:name")) for node in body.iter(qn("w:bookmarkStart"))}
    assert {"report", "report_3"} <= names
    notes = etree.fromstring(parts[f"word/{note_style}s.xml"])
    assert {node.get(qn("w:id")) for node in notes if not node.get(qn("w:type"))} == {"7", "8"}


@pytest.mark.parametrize(
    "edit",
    [
        "body",
        "cell",
        "header",
        "footer",
        "header_link",
        "image",
        "bookmark",
        "note",
        "new_math",
        "margins",
    ],
)
def test_independent_template_edits_are_reported_in_the_affected_part(tmp_path, edit):
    compiler, source, output, path = _case(tmp_path)
    assert compiler.verify(source, output).ok
    parts = read_parts(output)
    part = "word/document.xml"
    if edit.startswith("header"):
        part = next(
            name for name in parts if name.startswith("word/header") and name.endswith(".xml")
        )
    elif edit == "footer":
        part = next(
            name for name in parts if name.startswith("word/footer") and name.endswith(".xml")
        )
    elif edit == "note":
        part = "word/footnotes.xml"
    root = etree.fromstring(parts[part])
    if edit == "body":
        paragraph = root.find(f"{qn('w:body')}/{qn('w:p')}")
        paragraph.getparent().remove(paragraph)
    elif edit == "cell":
        next(root.iter(qn("w:tc"))).find(
            f"{qn('w:p')}/{qn('w:r')}/{qn('w:t')}"
        ).text = "Changed cell"
    elif edit in {"header", "footer", "note"}:
        next(root.iter(qn("w:t"))).text = "Edited retained content"
    elif edit == "header_link":
        next(root.iter(qn("w:hyperlink"))).set(qn("r:id"), "unusedId")
        compiler.config.validation.validate_relationships = False
    elif edit == "image":
        media = next(name for name in parts if name.startswith("word/media/"))
        image = BytesIO()
        Image.new("RGB", (16, 10), "red").save(image, format="PNG")
        parts[media] = image.getvalue()
    elif edit == "bookmark":
        marker = next(root.iter(qn("w:bookmarkEnd")))
        marker.getparent().remove(marker)
        root.find(qn("w:body")).findall(qn("w:p"))[-1].append(marker)
    elif edit == "new_math":
        next(node for node in root.iter(qn("m:t")) if node.text == "x").text = "z"
    elif edit == "margins":
        next(root.iter(qn("w:pgMar"))).set(qn("w:left"), "500")
    parts[part] = etree.tostring(root)
    result = compiler.verify(source, write_parts(parts))
    assert not result.ok
    assert any(
        finding.code in {"VERIFY301", "VERIFY302", "VERIFY303"} and finding.part == part
        for finding in result.findings
    ), result.to_json()


def test_retained_native_math_cannot_hide_an_edited_source_equation(tmp_path):
    template = Compiler().compile_string("Retained $a^2$.").output_bytes
    path = tmp_path / "company.docx"
    path.write_bytes(template)
    source = tmp_path / "report.md"
    source.write_text("Source $x^2$.", encoding="utf-8")
    compiler = Compiler(RenderConfig(template=path))
    output = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    assert compiler.verify(source, output).ok
    commented = read_parts(output)
    root = etree.fromstring(commented["word/document.xml"])
    root.find(f".//{qn('m:oMath')}").insert(0, etree.Comment("Editor annotation"))
    commented["word/document.xml"] = etree.tostring(root)
    assert compiler.verify(source, write_parts(commented)).ok
    for symbol in ("a", "x"):
        parts = read_parts(output)
        root = etree.fromstring(parts["word/document.xml"])
        next(node for node in root.iter(qn("m:t")) if node.text == symbol).text = "z"
        parts["word/document.xml"] = etree.tostring(root)
        result = compiler.verify(source, write_parts(parts))
        assert any(finding.code == "VERIFY303" for finding in result.findings), result.to_json()


def test_static_template_verification_cli_returns_success_json(tmp_path, capsys):
    compiler, source, output, path = _case(tmp_path)
    assert (
        main(
            [
                "verify",
                str(source),
                str(source.with_suffix(".docx")),
                "--template",
                str(path),
                "--bengali-font",
                "auto",
                "--json",
            ]
        )
        == 0
    )
    result = json.loads(capsys.readouterr().out)
    assert result["ok"] and result["findings"] == []


def test_unchecked_template_content_is_explicit_instead_of_a_full_match(tmp_path):
    template = Document()
    object_node = OxmlElement("w:object")
    template.add_paragraph().add_run()._r.append(object_node)
    path = tmp_path / "company.docx"
    template.save(path)
    source = tmp_path / "report.md"
    source.write_text("Body.", encoding="utf-8")
    compiler = Compiler(RenderConfig(template=path))
    output = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    result = compiler.verify(source, output)
    assert not result.ok
    assert any(f.code == "VERIFY304" and f.source_file == str(path) for f in result.findings)


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_template_and_output_notes_follow_their_relationships_after_a_part_rename(tmp_path, kind):
    compiler, source, output, template = _case(tmp_path, note_style=kind)

    def renamed(blob):
        parts = read_parts(blob)
        old = f"word/{kind}s.xml"
        new = f"word/retained-{kind}s.xml"
        parts[new] = parts.pop(old)
        old_rels = f"word/_rels/{kind}s.xml.rels"
        if old_rels in parts:
            parts[f"word/_rels/retained-{kind}s.xml.rels"] = parts.pop(old_rels)
        relationships = etree.fromstring(parts["word/_rels/document.xml.rels"])
        for relation in relationships:
            if relation.get("Type", "").endswith(f"/{kind}s"):
                relation.set("Target", new.removeprefix("word/"))
        parts["word/_rels/document.xml.rels"] = etree.tostring(relationships)
        types = etree.fromstring(parts["[Content_Types].xml"])
        for item in types:
            if item.get("PartName") == "/" + old:
                item.set("PartName", "/" + new)
        parts["[Content_Types].xml"] = etree.tostring(types)
        return write_parts(parts)

    assert compiler.verify(source, renamed(output)).ok
    template.write_bytes(renamed(template.read_bytes()))
    result = compiler.compile_file(source, source.with_suffix(".docx"))
    verified = compiler.verify(source, result.output_bytes)
    assert verified.ok, verified.to_json()
    inspection = inspect_docx_bytes(result.output_bytes)
    assert getattr(inspection, f"{kind}_definitions") == 2
    assert inspection.equations == 2
    parts = read_parts(result.output_bytes)
    part = f"word/retained-{kind}s.xml"
    notes = etree.fromstring(parts[part])
    notes.append(deepcopy(next(node for node in notes if node.get(qn("w:id")) == "8")))
    parts[part] = etree.tostring(notes)
    with pytest.raises(MddocxError) as caught:
        validate_docx_package(write_parts(parts), compiler.config.validation)
    assert caught.value.diagnostic.code == "DOCX420"


@pytest.mark.parametrize(
    "mode", ["title", "section", "page", "total", "both", "x_of_y", "empty", "first_even"]
)
@pytest.mark.parametrize("with_template", [False, True])
def test_header_footer_override_fields_verify_and_detect_independent_edits(
    tmp_path, mode, with_template
):
    template = Document()
    template.sections[0].header.paragraphs[0].text = "Old header"
    template.sections[0].footer.paragraphs[0].text = "Old footer"
    template.add_section(WD_SECTION.CONTINUOUS)
    path = tmp_path / "company.docx"
    template.save(path)
    config = RenderConfig(template=path if with_template else None, title="Report title")
    if mode == "title":
        config.header.document_title = True
    elif mode == "section":
        config.header.section_title = True
        config.style_map.mapping["MD Heading 1"] = "Heading 6"
    elif mode == "empty":
        config.header.enabled = True
        config.footer.enabled = True
    elif mode == "first_even":
        for settings in (config.header, config.footer):
            settings.different_first_page = settings.different_odd_even = True
            settings.first_page_text = "First {TITLE}"
            settings.even_page_text = "Even {PAGE} / {NUMPAGES}"
    else:
        config.footer.text = "Footer {AUTHOR}"
        config.footer.page_number = mode in {"page", "both"}
        config.footer.num_pages = mode in {"total", "both"}
        config.footer.page_x_of_y = mode == "x_of_y"
    source = tmp_path / "report.md"
    source.write_text(
        "# Report\n\n<!-- sectionbreak orientation=landscape -->\n\nBody.", encoding="utf-8"
    )
    compiler = Compiler(config)
    output = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    verified = compiler.verify(source, output)
    assert verified.ok, verified.to_json()
    parts = read_parts(output)
    part = next(
        name
        for name in parts
        if name.startswith(("word/header", "word/footer")) and name.endswith(".xml")
    )
    root = etree.fromstring(parts[part])
    paragraph = root.find(qn("w:p"))
    paragraph.append(OxmlElement("w:r"))
    text = OxmlElement("w:t")
    text.text = "Unexpected header text"
    paragraph[-1].append(text)
    parts[part] = etree.tostring(root)
    changed = compiler.verify(source, write_parts(parts))
    assert any(f.code == "VERIFY303" and f.part == part for f in changed.findings), (
        changed.to_json()
    )


@pytest.mark.parametrize("flag", ["first", "even"])
def test_template_header_visibility_settings_are_verified(tmp_path, flag):
    compiler, source, output, path = _case(tmp_path)
    compiler.config.header.different_first_page = True
    compiler.config.header.different_odd_even = True
    compiler.config.header.first_page_text = "First page"
    compiler.config.header.even_page_text = "Even page"
    output = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    assert compiler.verify(source, output).ok
    parts = read_parts(output)
    part = "word/document.xml" if flag == "first" else "word/settings.xml"
    root = etree.fromstring(parts[part])
    node = next(root.iter(qn("w:titlePg" if flag == "first" else "w:evenAndOddHeaders")))
    node.set(qn("w:val"), "0")
    parts[part] = etree.tostring(root)
    result = compiler.verify(source, write_parts(parts))
    assert any(f.code == "VERIFY303" and f.part == part for f in result.findings), result.to_json()


def test_configured_title_subtitle_and_caption_styles_keep_their_source_roles(tmp_path):
    template = Document()
    mapping = {
        "MD Title": "Company Title",
        "MD Subtitle": "Company Subtitle",
        "MD Caption": "Company Caption",
    }
    for name in mapping.values():
        template.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    path = tmp_path / "company.docx"
    template.save(path)
    config = RenderConfig(template=path, title="Report")
    config.style_map.mapping.update(mapping)
    config.title_page.enabled = True
    config.title_page.subtitle = "Subtitle"
    config.title_page.date = "2026"
    source = tmp_path / "report.md"
    source.write_text(
        "# Findings\n\n| A |\n| --- |\n| 1 |\n\nTable: Values {#values}", encoding="utf-8"
    )
    compiler = Compiler(config)
    output = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    result = compiler.verify(source, output)
    assert result.ok, result.to_json()


def test_implicit_final_template_section_is_explicitly_unchecked_without_crashing(tmp_path):
    template = Document()
    template.add_paragraph("Retained introduction.")
    body = template._element.body
    body.remove(body.find(qn("w:sectPr")))
    path = tmp_path / "company.docx"
    template.save(path)
    source = tmp_path / "report.md"
    source.write_text("Source paragraph.", encoding="utf-8")
    compiler = Compiler(RenderConfig(template=path))
    output = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    result = compiler.verify(source, output)
    assert not result.ok
    assert any(f.code == "VERIFY304" and "Implicit final" in f.message for f in result.findings)


def test_template_cached_field_math_is_not_compared_as_retained_body_math(tmp_path):
    equation = etree.fromstring(
        read_parts(Compiler().compile_string("$a^2$.").output_bytes)["word/document.xml"]
    ).find(f".//{qn('m:oMath')}")
    template = Document()
    paragraph = template.add_paragraph("Retained ")
    add_field(paragraph, " DATE ", "Old cached date")
    paragraph._p.insert(len(paragraph._p) - 1, equation)
    path = tmp_path / "company.docx"
    template.save(path)
    source = tmp_path / "report.md"
    source.write_text("Source $x^2$.", encoding="utf-8")
    compiler = Compiler(RenderConfig(template=path))
    output = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    assert compiler.verify(source, output).ok
    parts = read_parts(output)
    root = etree.fromstring(parts["word/document.xml"])
    next(node for node in root.iter(qn("m:t")) if node.text == "a").text = "z"
    parts["word/document.xml"] = etree.tostring(root)
    result = compiler.verify(source, write_parts(parts))
    assert result.ok, result.to_json()


def test_template_inline_content_control_text_is_compared(tmp_path):
    template = Document()
    paragraph = template.add_paragraph("Retained ")
    control = OxmlElement("w:sdt")
    content = OxmlElement("w:sdtContent")
    run = OxmlElement("w:r")
    text = OxmlElement("w:t")
    text.text = "controlled text"
    run.append(text)
    content.append(run)
    control.append(content)
    paragraph._p.append(control)
    path = tmp_path / "company.docx"
    template.save(path)
    source = tmp_path / "report.md"
    source.write_text("Source body.", encoding="utf-8")
    compiler = Compiler(RenderConfig(template=path))
    output = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    assert compiler.verify(source, output).ok
    parts = read_parts(output)
    root = etree.fromstring(parts["word/document.xml"])
    next(root.iter(qn("w:sdtContent"))).find(f"{qn('w:r')}/{qn('w:t')}").text = "Edited control"
    parts["word/document.xml"] = etree.tostring(root)
    assert not compiler.verify(source, write_parts(parts)).ok


def test_template_automatic_toc_and_caret_bookmarks_can_be_regenerated(tmp_path):
    template = Document()
    paragraph = template.add_paragraph("Retained text.")
    for ident, name in [(20, "_Toc123"), (21, "_GoBack"), (22, "keep_this")]:
        add_bookmark(paragraph, name, ident)
    path = tmp_path / "company.docx"
    template.save(path)
    source = tmp_path / "report.md"
    source.write_text("Source text.", encoding="utf-8")
    compiler = Compiler(RenderConfig(template=path))
    output = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    parts = read_parts(output)
    root = etree.fromstring(parts["word/document.xml"])
    for marker in list(root.iter(qn("w:bookmarkStart"), qn("w:bookmarkEnd"))):
        if marker.get(qn("w:id")) in {"20", "21"}:
            marker.getparent().remove(marker)
    parts["word/document.xml"] = etree.tostring(root)
    result = compiler.verify(source, write_parts(parts))
    assert result.ok, result.to_json()


@pytest.mark.parametrize("attribute", ["page", "margin"])
@pytest.mark.parametrize("preserve", [False, True])
def test_malformed_template_geometry_is_an_actionable_input_error(tmp_path, attribute, preserve):
    template = Document()
    section = template.sections[0]._sectPr
    section.find(qn("w:pgSz" if attribute == "page" else "w:pgMar")).set(
        qn("w:w" if attribute == "page" else "w:left"), "invalid"
    )
    path = tmp_path / "company.docx"
    template.save(path)
    source = tmp_path / "report.md"
    source.write_text("Body.", encoding="utf-8")
    output = source.with_suffix(".docx")
    output.write_bytes(b"previous output")
    compiler = Compiler(RenderConfig(template=path, preserve_template_page_setup=preserve))
    for action in [
        lambda: compiler.compile_file(source, output),
        lambda: compiler.verify(source, Compiler().compile_string("Body.").output_bytes),
    ]:
        with pytest.raises(MddocxError) as caught:
            action()
        assert caught.value.diagnostic.code == "DOCX301"
        assert caught.value.diagnostic.source_file == str(path.resolve())
        assert caught.value.diagnostic.remediation
        assert output.read_bytes() == b"previous output"


def test_project_rechecks_cached_templates_with_renamed_duplicate_note_ids(tmp_path, monkeypatch):
    import mddocx.inspection as inspection
    import mddocx.project as project

    template = Document()
    part = open_note_part(template.part, FOOTNOTE)
    for text in ("First note", "Duplicate note"):
        append_note(part, 7, FOOTNOTE).add_run(text)
    append_note_reference(template.add_paragraph("Retained note."), 7, FOOTNOTE)
    path = tmp_path / "company.docx"
    template.save(path)
    parts = read_parts(path.read_bytes())
    parts["word/renamed-notes.xml"] = parts.pop("word/footnotes.xml")
    relations = etree.fromstring(parts["word/_rels/document.xml.rels"])
    for relation in relations:
        if relation.get("Type", "").endswith("/footnotes"):
            relation.set("Target", "renamed-notes.xml")
    parts["word/_rels/document.xml.rels"] = etree.tostring(relations)
    types = etree.fromstring(parts["[Content_Types].xml"])
    for item in types:
        if item.get("PartName") == "/word/footnotes.xml":
            item.set("PartName", "/word/renamed-notes.xml")
    parts["[Content_Types].xml"] = etree.tostring(types)
    path.write_bytes(write_parts(parts))
    (tmp_path / "main.md").write_text("Source body.", encoding="utf-8")
    manifest = tmp_path / "mddocx.yml"
    manifest.write_text(
        "version: 1\nsources: [main.md]\nrender:\n  template: company.docx\n", encoding="utf-8"
    )
    with monkeypatch.context() as legacy:
        legacy.setattr(project, "_PROJECT_ENGINE_VERSION", "mddocx-project-v39")
        legacy.setattr(inspection, "note_part_path", lambda *args: None)
        old = build_project(manifest)
        assert build_project(manifest).skipped
    old_output = old.output_path.read_bytes()
    state = tmp_path / ".mddocx" / "build-state.json"
    old_state = state.read_bytes()
    for _ in range(2):
        with pytest.raises(MddocxError) as caught:
            build_project(manifest)
        assert caught.value.diagnostic.code == "DOCX420"
        assert old.output_path.read_bytes() == old_output
        assert state.read_bytes() == old_state


@pytest.mark.parametrize("location", ["body", "header", "footer", "footnote", "endnote"])
@pytest.mark.parametrize("note_style", ["footnote", "endnote"])
def test_original_linked_template_image_reports_incomplete_coverage_without_fetching(
    tmp_path, monkeypatch, location, note_style
):
    image = tmp_path / "image.png"
    Image.new("RGB", (8, 8), "blue").save(image)
    template = Document()
    if location in {"footnote", "endnote"}:
        spec = FOOTNOTE if location == "footnote" else ENDNOTE
        part = open_note_part(template.part, spec)
        append_note_reference(template.add_paragraph("Original note."), 7, spec)
        paragraph = append_note(part, 7, spec)
        part_name = f"word/{location}s.xml"
    elif location in {"header", "footer"}:
        story = getattr(template.sections[0], location)
        paragraph = story.paragraphs[0]
        part_name = str(story.part.partname).lstrip("/")
    else:
        paragraph = template.add_paragraph()
        part_name = "word/document.xml"
    paragraph.add_run().add_picture(str(image))
    stream = BytesIO()
    template.save(stream)
    parts = read_parts(stream.getvalue())
    root = etree.fromstring(parts[part_name])
    blip = next(root.iter(qn("a:blip")))
    ident = blip.attrib.pop(qn("r:embed"))
    blip.set(qn("r:link"), ident)
    folder, leaf = part_name.rsplit("/", 1)
    relation_name = f"{folder}/_rels/{leaf}.rels"
    relations = etree.fromstring(parts[relation_name])
    for relation in relations:
        if relation.get("Id") == ident:
            relation.set("Target", "https://example.org/image.png")
            relation.set("TargetMode", "External")
    parts[part_name] = etree.tostring(root)
    parts[relation_name] = etree.tostring(relations)
    path = tmp_path / "company.docx"
    path.write_bytes(write_parts(parts))
    source = tmp_path / "report.md"
    source.write_text("Body.", encoding="utf-8")
    compiler = Compiler(RenderConfig(template=path))
    compiler.config.notes.style = note_style
    output = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes

    def forbidden(*args, **kwargs):
        raise AssertionError("Verification must not fetch a linked picture")

    monkeypatch.setattr("urllib.request.OpenerDirector.open", forbidden)
    result = compiler.verify(source, output)
    assert {finding.code for finding in result.findings} == {"VERIFY304"}
    assert {finding.part for finding in result.findings} == {part_name}
    output_parts = read_parts(output)
    edited_relations = etree.fromstring(output_parts[relation_name])
    for relation in edited_relations:
        if relation.get("Target") == "https://example.org/image.png":
            relation.set("Target", "https://example.org/changed.png")
    output_parts[relation_name] = etree.tostring(edited_relations)
    changed = compiler.verify(source, write_parts(output_parts))
    assert "VERIFY303" in {finding.code for finding in changed.findings}


@pytest.mark.parametrize("kind", ["header", "footer"])
@pytest.mark.parametrize("variant", ["first", "even"])
def test_cli_first_even_overrides_preserve_the_default_template_story(
    tmp_path, capsys, kind, variant
):
    template = Document()
    getattr(template.sections[0], kind).paragraphs[0].text = "Retained default story"
    path = tmp_path / "company.docx"
    template.save(path)
    source = tmp_path / "report.md"
    source.write_text("Body.", encoding="utf-8")
    options = [
        "--template",
        str(path),
        "--different-first-page" if variant == "first" else "--different-odd-even",
        f"--{variant}-{kind}",
        "Specific page story",
        "--json",
    ]
    assert main([str(source), *options]) == 0
    capsys.readouterr()
    actual = getattr(Document(source.with_suffix(".docx")).sections[0], kind)
    assert actual.paragraphs[0].text == "Retained default story"
    assert main(["verify", str(source), str(source.with_suffix(".docx")), *options]) == 0
    assert json.loads(capsys.readouterr().out)["ok"]


@pytest.mark.parametrize("with_template", [False, True])
@pytest.mark.parametrize(
    "options",
    [
        ["--header", "Team {TITLE}", "--footer", "Confidential {AUTHOR}", "--page-numbers"],
        ["--num-pages", "--footer", "Total"],
        ["--page-x-of-y"],
        [
            "--different-first-page",
            "--first-header",
            "First {TITLE}",
            "--first-footer",
            "First {PAGE}",
        ],
        ["--different-odd-even", "--even-header", "Even", "--even-footer", "Even {PAGE}"],
        ["--override-template-page-setup", "--page-size", "Letter", "--orientation", "landscape"],
    ],
)
def test_cli_conversion_and_verification_share_header_footer_and_page_options(
    tmp_path, capsys, with_template, options
):
    source = tmp_path / "report.md"
    source.write_text("# Report\n\nBody.", encoding="utf-8")
    if with_template:
        template = Document()
        template.add_paragraph("Retained introduction.")
        template.sections[0].page_width = Mm(260)
        template.sections[0].page_height = Mm(330)
        path = tmp_path / "company.docx"
        template.save(path)
        options = [*options, "--template", str(path)]
    options = [*options, "--title", "Report title", "--author", "Author", "--json"]
    assert main([str(source), *options]) == 0
    capsys.readouterr()
    original = source.with_suffix(".docx").read_bytes()
    assert main(["verify", str(source), str(source.with_suffix(".docx")), *options]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] and report["findings"] == []
    assert source.with_suffix(".docx").read_bytes() == original


def test_cli_header_footer_arguments_have_one_conversion_verification_contract():
    conversion = build_parser()._option_string_actions
    verification = _parser_verify()._option_string_actions
    options = {
        "--header",
        "--footer",
        "--page-numbers",
        "--num-pages",
        "--page-x-of-y",
        "--different-first-page",
        "--different-odd-even",
        "--first-header",
        "--even-header",
        "--first-footer",
        "--even-footer",
        "--override-template-page-setup",
    }
    for option in options:
        before, after = conversion[option], verification[option]
        assert (before.dest, before.default, before.nargs, before.type) == (
            after.dest,
            after.default,
            after.nargs,
            after.type,
        )
