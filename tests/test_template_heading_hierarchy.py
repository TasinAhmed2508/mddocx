from io import BytesIO

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
import pytest

from mddocx import Compiler, RenderConfig, build_project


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
