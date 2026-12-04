from io import BytesIO
from zipfile import ZipFile

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
import pytest

from mddocx import Compiler, RenderConfig, build_project, render_many
from mddocx.ooxml.fields import read_field_instructions
from mddocx.ooxml.package import read_parts


def _outline(style, level):
    node = OxmlElement("w:outlineLvl")
    node.set(qn("w:val"), str(level))
    style.element.get_or_add_pPr().append(node)


@pytest.mark.parametrize("mapping", [True, False])
@pytest.mark.parametrize(
    "inheritance", ["missing", "wrong", "body", "matching", "inherited_wrong", "inherited_matching"]
)
def test_template_heading_styles_keep_source_hierarchy_and_original_formatting(
    tmp_path, mapping, inheritance
):
    template = Document()
    names = []
    for level in range(1, 7):
        name = f"Company {level}" if mapping else f"MD Heading {level}"
        names.append(name)
        style = template.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        style.font.name = "Georgia"
        style.font.bold = True
        if inheritance != "missing":
            owner = style
            if inheritance.startswith("inherited_"):
                owner = template.styles.add_style(f"Base {level}", WD_STYLE_TYPE.PARAGRAPH)
                style.base_style = owner
            outline_level = level - 1 if inheritance.endswith("matching") else level % 6
            if inheritance == "body":
                outline_level = 9
            _outline(owner, outline_level)
    path = tmp_path / "company.docx"
    template.save(path)
    original = path.read_bytes()
    original_styles = {name: template.styles[name].element.xml for name in names}
    config = RenderConfig(template=path)
    if mapping:
        config.style_map.mapping = {
            f"MD Heading {level}": name for level, name in enumerate(names, 1)
        }
    source = "\n\n".join(f"{'#' * level} Heading {level}" for level in range(1, 7))
    result = Compiler(config).compile_string(source)
    actual = Document(BytesIO(result.output_bytes))
    for level, (paragraph, name) in enumerate(zip(actual.paragraphs, names), 1):
        assert paragraph.text == f"Heading {level}"
        assert paragraph.style.name == name
        assert paragraph.style.font.name == "Georgia"
        assert paragraph.style.font.bold is True
        assert actual.styles[name].element.xml == original_styles[name]
        direct = paragraph._p.find(f"{qn('w:pPr')}/{qn('w:outlineLvl')}")
        if inheritance.endswith("matching"):
            assert direct is None
        else:
            assert direct is not None and direct.get(qn("w:val")) == str(level - 1)
    assert path.read_bytes() == original


def test_generated_abstract_and_bibliography_use_native_mapped_heading_levels(tmp_path):
    template = Document()
    style = template.styles.add_style("Company Heading", WD_STYLE_TYPE.PARAGRAPH)
    style.font.name = "Georgia"
    path = tmp_path / "company.docx"
    template.save(path)
    references = tmp_path / "references.json"
    references.write_text('[{"id":"a","title":"Reference title","type":"book"}]', encoding="utf-8")
    config = RenderConfig(template=path)
    config.style_map.mapping["MD Heading 1"] = "Company Heading"
    config.abstract.text = "Abstract text."
    config.citations.bibliography = references
    config.citations.auto_bibliography = True
    result = Compiler(config).compile_string("Body [@a].")
    actual = Document(BytesIO(result.output_bytes))
    headings = [p for p in actual.paragraphs if p.style.name == "Company Heading"]
    assert [p.text for p in headings] == ["Abstract", "References"]
    assert all(
        p._p.find(f"{qn('w:pPr')}/{qn('w:outlineLvl')}").get(qn("w:val")) == "0" for p in headings
    )


@pytest.mark.parametrize("outline", [None, 0, 9])
def test_mapped_explicit_bibliography_heading_is_not_duplicated(tmp_path, outline):
    template = Document()
    style = template.styles.add_style("Company Heading", WD_STYLE_TYPE.PARAGRAPH)
    if outline is not None:
        _outline(style, outline)
    path = tmp_path / "company.docx"
    template.save(path)
    references = tmp_path / "references.json"
    references.write_text('[{"id":"a","title":"Reference title","type":"book"}]', encoding="utf-8")
    config = RenderConfig(template=path)
    config.style_map.mapping["MD Heading 1"] = "Company Heading"
    config.citations.bibliography = references
    config.citations.auto_bibliography = True
    result = Compiler(config).compile_string("Body [@a].\n\n# References")
    actual = Document(BytesIO(result.output_bytes))
    assert [p.text for p in actual.paragraphs].count("References") == 1


def test_project_rebuilds_cache_with_missing_heading_outline(tmp_path, monkeypatch):
    import mddocx.project as project
    from mddocx.render.renderer import DocxRenderer

    template = Document()
    template.styles.add_style("MD Heading 2", WD_STYLE_TYPE.PARAGRAPH)
    template.save(tmp_path / "company.docx")
    (tmp_path / "main.md").write_text("## Heading", encoding="utf-8")
    manifest = tmp_path / "mddocx.yml"
    manifest.write_text(
        "version: 1\nsources: [main.md]\nrender:\n  template: company.docx\n",
        encoding="utf-8",
    )
    with monkeypatch.context() as legacy:
        legacy.setattr(project, "_PROJECT_ENGINE_VERSION", "mddocx-project-v35")
        legacy.setattr(
            DocxRenderer,
            "_add_heading",
            lambda renderer, level: renderer._add_paragraph(f"MD Heading {level}"),
        )
        old = build_project(manifest)
        heading = Document(old.output_path).paragraphs[0]
        assert heading.style.name == "MD Heading 2"
        assert heading._p.find(f"{qn('w:pPr')}/{qn('w:outlineLvl')}") is None
        assert build_project(manifest).skipped
    updated = build_project(manifest)
    assert updated.built and updated.fingerprint != old.fingerprint
    heading = Document(updated.output_path).paragraphs[0]
    assert heading._p.find(f"{qn('w:pPr')}/{qn('w:outlineLvl')}").get(qn("w:val")) == "1"
    assert build_project(manifest).skipped


@pytest.mark.parametrize("target_level", [1, 6, 9])
def test_builtin_heading_mappings_retain_native_source_levels_with_derived_styles(
    tmp_path, target_level
):
    template = Document()
    target = template.styles[f"Heading {target_level}"]
    target.font.name = "Georgia"
    original_style = target.element.xml
    path = tmp_path / "company.docx"
    template.save(path)
    original = path.read_bytes()
    config = RenderConfig(template=path)
    config.style_map.mapping = {
        f"MD Heading {level}": f"Heading {target_level}" for level in range(1, 7)
    }
    original_mapping = dict(config.style_map.mapping)
    source = "\n\n".join(f"{'#' * level} Heading {level}" for level in range(1, 7))
    result = Compiler(config).compile_string(source)
    actual = Document(BytesIO(result.output_bytes))
    assert actual.styles[f"Heading {target_level}"].element.xml == original_style
    for level, paragraph in enumerate(actual.paragraphs, 1):
        if level == target_level:
            assert paragraph.style.name == f"Heading {target_level}"
        else:
            assert paragraph.style.name != f"Heading {target_level}"
            assert paragraph.style.base_style.name == f"Heading {target_level}"
            assert paragraph.style.element.find(f"{qn('w:pPr')}/{qn('w:outlineLvl')}").get(
                qn("w:val")
            ) == str(level - 1)
        assert paragraph.runs[0].font.name is None
    assert config.style_map.mapping == original_mapping
    assert path.read_bytes() == original


def test_derived_heading_styles_keep_header_fields_and_avoid_name_and_id_collisions(tmp_path):
    template = Document()
    base_name = "MD Heading 1 from Heading 2"
    reserved = template.styles.add_style(base_name, WD_STYLE_TYPE.PARAGRAPH)
    colliding_id = template.styles.add_style(base_name + " (2)", WD_STYLE_TYPE.PARAGRAPH)
    colliding_id.name = "Unrelated company style"
    original = {style.name: style.element.xml for style in (reserved, colliding_id)}
    path = tmp_path / "company.docx"
    template.save(path)
    config = RenderConfig(template=path)
    config.style_map.mapping["MD Heading 1"] = "Heading 2"
    config.header.section_title = True
    result = Compiler(config).compile_string("# First\n\n# Second")
    actual = Document(BytesIO(result.output_bytes))
    first, second = actual.paragraphs
    assert first.style.name == second.style.name == base_name + " (2)"
    assert first.style.style_id != actual.styles["Unrelated company style"].style_id
    style_ids = [style.style_id.casefold() for style in actual.styles]
    assert len(style_ids) == len(set(style_ids))
    assert {name: actual.styles[name].element.xml for name in original} == original
    instructions = read_field_instructions(actual.sections[0].header._element)
    assert any(words[:2] == ("STYLEREF", first.style.name) for words in instructions)


def test_extension_can_change_builtin_heading_mapping_between_headings(tmp_path):
    from mddocx.ast.block import Heading

    class ChangeHeadingStyle:
        def render_block(self, renderer, node):
            if isinstance(node, Heading) and node.children[0].text == "Second":
                renderer.config.style_map.mapping["MD Heading 2"] = "Heading 3"
            return False

    config = RenderConfig(extensions=(ChangeHeadingStyle(),))
    config.style_map.mapping["MD Heading 2"] = "Heading 1"
    result = Compiler(config).compile_string("## First\n\n## Second")
    actual = Document(BytesIO(result.output_bytes))
    assert [p.style.base_style.name for p in actual.paragraphs] == ["Heading 1", "Heading 3"]
    assert all(
        p.style.element.find(f"{qn('w:pPr')}/{qn('w:outlineLvl')}").get(qn("w:val")) == "1"
        for p in actual.paragraphs
    )


def test_reused_renderer_recreates_derived_styles_for_each_package(monkeypatch):
    from mddocx.render.renderer import DocxRenderer

    config = RenderConfig()
    config.style_map.mapping["MD Heading 2"] = "Heading 1"
    compiler = Compiler(config)
    document = compiler.normalize(compiler.parse_string("## Findings").document).document
    renderer = DocxRenderer()
    monkeypatch.setattr("zipfile.time.localtime", lambda *args: (2020, 1, 1, 0, 0, 0))
    first = renderer.render(document, config)
    monkeypatch.setattr("zipfile.time.localtime", lambda *args: (2021, 1, 1, 0, 0, 0))
    second = renderer.render(document, config)
    with ZipFile(BytesIO(first)) as before, ZipFile(BytesIO(second)) as after:
        assert before.infolist()[0].date_time != after.infolist()[0].date_time
    # The internal renderer precedes the service's deterministic ZIP finalization.
    assert read_parts(first) == read_parts(second)


def test_builtin_heading_mappings_are_reproducible_in_serial_and_parallel_batches(tmp_path):
    sources = [tmp_path / "first.md", tmp_path / "second.md"]
    for source in sources:
        source.write_text("# Report\n\n## Findings", encoding="utf-8")
    config = RenderConfig()
    config.reproducibility.enabled = True
    config.style_map.mapping = {"MD Heading 1": "Heading 2", "MD Heading 2": "Heading 1"}
    config.header.section_title = True
    serial = render_many(sources, tmp_path / "serial", config=config)
    parallel = render_many(sources, tmp_path / "parallel", config=config, jobs=2)
    assert all(result.ok for result in [*serial, *parallel])
    assert [result.output_path.read_bytes() for result in serial] == [
        result.output_path.read_bytes() for result in parallel
    ]
    assert all(
        Compiler(config).verify(source, result.output_path).ok
        for source, result in zip(sources, serial)
    )


def test_generated_headings_mapped_to_builtin_styles_verify_cleanly(tmp_path):
    references = tmp_path / "references.json"
    references.write_text('[{"id":"a","title":"Reference title","type":"book"}]', encoding="utf-8")
    source = tmp_path / "report.md"
    source.write_text("Body [@a].", encoding="utf-8")
    config = RenderConfig()
    config.style_map.mapping["MD Heading 1"] = "Heading 2"
    config.abstract.text = "Abstract text."
    config.citations.bibliography = references
    config.citations.style = "numeric"
    config.citations.auto_bibliography = True
    compiler = Compiler(config)
    result = compiler.compile_file(source, source.with_suffix(".docx"))
    document = Document(BytesIO(result.output_bytes))
    headings = [p for p in document.paragraphs if p.text in {"Abstract", "References"}]
    assert len(headings) == 2
    assert all(p.style.base_style.name == "Heading 2" for p in headings)
    assert all(
        p.style.element.find(f"{qn('w:pPr')}/{qn('w:outlineLvl')}").get(qn("w:val")) == "0"
        for p in headings
    )
    assert compiler.verify(source, result.output_bytes).ok


def test_project_rebuilds_cached_outline_overridden_by_builtin_base_style(tmp_path, monkeypatch):
    from importlib import import_module

    import mddocx.project as project

    renderer_module = import_module("mddocx.render.renderer")

    template = Document()
    builtin = template.styles["Heading 1"]
    builtin.element.find(f"{qn('w:pPr')}/{qn('w:outlineLvl')}").set(qn("w:val"), "1")
    style = template.styles.add_style("MD Heading 2", WD_STYLE_TYPE.PARAGRAPH)
    style.base_style = builtin
    template.save(tmp_path / "company.docx")
    (tmp_path / "main.md").write_text("## Findings", encoding="utf-8")
    manifest = tmp_path / "mddocx.yml"
    manifest.write_text(
        "version: 1\nsources: [main.md]\nrender:\n  template: company.docx\n", encoding="utf-8"
    )
    with monkeypatch.context() as legacy:
        legacy.setattr(project, "_PROJECT_ENGINE_VERSION", "mddocx-project-v36")
        legacy.setattr(renderer_module, "paragraph_outline_level", lambda paragraph: 1)
        old = build_project(manifest)
        assert (
            Document(old.output_path).paragraphs[0]._p.find(f"{qn('w:pPr')}/{qn('w:outlineLvl')}")
            is None
        )
        assert build_project(manifest).skipped
    updated = build_project(manifest)
    assert updated.built and updated.fingerprint != old.fingerprint
    assert (
        Document(updated.output_path)
        .paragraphs[0]
        ._p.find(f"{qn('w:pPr')}/{qn('w:outlineLvl')}")
        .get(qn("w:val"))
        == "1"
    )
    assert build_project(manifest).skipped
