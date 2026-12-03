from io import BytesIO

from docx import Document
from docx.shared import Mm
import pytest

from mddocx import Compiler, Margins, RenderConfig, build_project
from mddocx.diagnostics import MddocxError


@pytest.mark.parametrize("size", ["A4", "Letter"])
@pytest.mark.parametrize("orientation", ["portrait", "landscape"])
def test_margins_use_effective_page_dimensions_in_conversion_and_verification(
    tmp_path, size, orientation
):
    config = RenderConfig()
    config.page.size = size
    config.page.orientation = orientation
    config.page.margins = (
        Margins(left=115, right=115, top=90, bottom=90)
        if orientation == "landscape"
        else Margins(left=90, right=90, top=130, bottom=130)
    )
    source = tmp_path / "report.md"
    source.write_text("# Report\n\n| A | B |\n| --- | --- |\n| 1 | 2 |", encoding="utf-8")
    compiler = Compiler(config)
    result = compiler.compile_file(source, source.with_suffix(".docx"))
    actual = Document(BytesIO(result.output_bytes))
    section = actual.sections[0]
    assert (section.page_width > section.page_height) == (orientation == "landscape")
    available = section.page_width - section.left_margin - section.right_margin
    assert available > 0
    assert section.page_height > section.top_margin + section.bottom_margin
    assert sum(column.width for column in actual.tables[0].columns) <= available
    assert compiler.verify(source, result.output_bytes).ok
    assert config.page.orientation == orientation


@pytest.mark.parametrize("size,width,height", [("A4", 210, 297), ("Letter", 215.9, 279.4)])
@pytest.mark.parametrize("orientation", ["portrait", "landscape"])
@pytest.mark.parametrize("axis", ["width", "height"])
def test_margins_cannot_consume_the_entire_configured_page(size, width, height, orientation, axis):
    if orientation == "landscape":
        width, height = height, width
    config = RenderConfig()
    config.page.size = size
    config.page.orientation = orientation
    if axis == "width":
        config.page.margins.left = config.page.margins.right = width / 2
    else:
        config.page.margins.top = config.page.margins.bottom = height / 2
    with pytest.raises(MddocxError) as caught:
        Compiler(config)
    assert caught.value.diagnostic.code == "CONFIG401"
    assert f"positive page content {axis}" in caught.value.diagnostic.message
    assert caught.value.diagnostic.remediation


@pytest.mark.parametrize("size", ["A4", "Letter"])
@pytest.mark.parametrize("orientation", ["portrait", "landscape"])
@pytest.mark.parametrize("recover", [False, True])
def test_rotation_rejects_margins_that_no_longer_fit_without_publishing(
    tmp_path, size, orientation, recover
):
    config = RenderConfig(recover=recover)
    config.page.size = size
    config.page.orientation = orientation
    if orientation == "portrait":
        config.page.margins = Margins(top=110, bottom=110)
        target, axis = "landscape", "height"
    else:
        config.page.margins = Margins(left=115, right=115)
        target, axis = "portrait", "width"
    source = tmp_path / "report.md"
    source.write_text(
        f"Before.\n\n<!-- sectionbreak orientation={target} -->\n\nAfter.", encoding="utf-8"
    )
    output = source.with_suffix(".docx")
    output.write_bytes(b"previous output")
    with pytest.raises(MddocxError) as caught:
        Compiler(config).compile_file(source, output)
    assert caught.value.diagnostic.code == "CONFIG401"
    assert f"positive page content {axis}" in caught.value.diagnostic.message
    assert output.read_bytes() == b"previous output"


@pytest.mark.parametrize("recover", [False, True])
def test_automatic_landscape_tables_validate_the_rotated_page(tmp_path, recover):
    config = RenderConfig(recover=recover)
    config.page.margins = Margins(top=110, bottom=110)
    config.table.auto_landscape = True
    config.table.landscape_min_columns = 2
    source = tmp_path / "report.md"
    source.write_text("Before.\n\n| A | B |\n| --- | --- |\n| 1 | 2 |", encoding="utf-8")
    output = source.with_suffix(".docx")
    output.write_bytes(b"previous output")
    with pytest.raises(MddocxError) as caught:
        Compiler(config).compile_file(source, output)
    assert caught.value.diagnostic.code == "CONFIG401"
    assert "positive page content height" in caught.value.diagnostic.message
    assert output.read_bytes() == b"previous output"


@pytest.mark.parametrize("preserve", [False, True])
def test_template_margin_validation_uses_the_effective_preservation_policy(tmp_path, preserve):
    template = Document()
    section = template.sections[0]
    section.page_width, section.page_height = Mm(120), Mm(200)
    section.left_margin = section.right_margin = Mm(70)
    path = tmp_path / "company.docx"
    template.save(path)
    original = path.read_bytes()
    source = tmp_path / "report.md"
    source.write_text("Body.", encoding="utf-8")
    output = source.with_suffix(".docx")
    output.write_bytes(b"previous output")
    compiler = Compiler(RenderConfig(template=path, preserve_template_page_setup=preserve))
    if preserve:
        with pytest.raises(MddocxError) as caught:
            compiler.compile_file(source, output)
        assert caught.value.diagnostic.code == "CONFIG401"
        assert "positive page content width" in caught.value.diagnostic.message
        assert output.read_bytes() == b"previous output"
    else:
        result = compiler.compile_file(source, output)
        actual = Document(BytesIO(result.output_bytes)).sections[0]
        assert actual.page_width > actual.left_margin + actual.right_margin
        assert actual.page_height > actual.top_margin + actual.bottom_margin
    assert path.read_bytes() == original


def test_project_rebuilds_output_from_before_rotated_margin_validation(tmp_path, monkeypatch):
    import mddocx.project as project
    from mddocx.render import sections

    (tmp_path / "main.md").write_text(
        "Before.\n\n<!-- sectionbreak orientation=landscape -->\n\nAfter.", encoding="utf-8"
    )
    template = Document()
    section = template.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    section.top_margin = section.bottom_margin = Mm(110)
    template.save(tmp_path / "company.docx")
    manifest = tmp_path / "mddocx.yml"
    manifest.write_text(
        "version: 1\nsources: [main.md]\nrender:\n  template: company.docx\n", encoding="utf-8"
    )
    with monkeypatch.context() as legacy:
        legacy.setattr(project, "_PROJECT_ENGINE_VERSION", "mddocx-project-v38")
        legacy.setattr(sections, "validate_page_margins", lambda *args: None)
        old = build_project(manifest)
        assert build_project(manifest).skipped
    previous_output = old.output_path.read_bytes()
    state = tmp_path / ".mddocx" / "build-state.json"
    previous_state = state.read_bytes()
    for _ in range(2):
        with pytest.raises(MddocxError) as caught:
            build_project(manifest)
        assert caught.value.diagnostic.code == "CONFIG401"
        assert old.output_path.read_bytes() == previous_output
        assert state.read_bytes() == previous_state
