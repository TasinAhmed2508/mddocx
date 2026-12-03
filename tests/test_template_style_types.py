from io import BytesIO
import json

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml.ns import qn
import pytest

from mddocx import Compiler, RenderConfig, build_project, render_many
from mddocx.cli import main
from mddocx.diagnostics import MddocxError
from mddocx.ooxml.sequence import get_or_add


@pytest.mark.parametrize("target", ["Strong", "Table Grid"])
@pytest.mark.parametrize("with_template", [False, True])
@pytest.mark.parametrize("missing", ["error", "warning"])
@pytest.mark.parametrize("recover", [False, True])
def test_paragraph_mapping_rejects_other_style_types_with_actionable_diagnostic(
    tmp_path, target, with_template, missing, recover
):
    template = tmp_path / "company.docx"
    Document().save(template)
    original_template = template.read_bytes()
    source = tmp_path / "report.md"
    source.write_text("Body.", encoding="utf-8")
    output = source.with_suffix(".docx")
    output.write_bytes(b"previous output")
    config = RenderConfig(template=template if with_template else None, recover=recover)
    config.style_map.mapping["MD Normal"] = target
    config.style_map.missing = missing
    with pytest.raises(MddocxError) as caught:
        Compiler(config).compile_file(source, output)
    diagnostic = caught.value.diagnostic
    assert (diagnostic.code, diagnostic.severity) == ("TEMPLATE402", "error")
    assert target in diagnostic.message and "MD Normal" in diagnostic.message
    assert "PARAGRAPH" in diagnostic.message
    assert diagnostic.remediation
    if with_template:
        assert diagnostic.source_file == str(template.resolve())
    assert output.read_bytes() == b"previous output"
    assert template.read_bytes() == original_template
    assert config.style_map.mapping == {"MD Normal": target}
    with pytest.raises(MddocxError) as verification_error:
        Compiler(config).verify(source, Compiler().compile_string("Body.").output_bytes)
    assert verification_error.value.diagnostic.code == "TEMPLATE402"


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("MD Normal", WD_STYLE_TYPE.CHARACTER),
        ("MD Code", WD_STYLE_TYPE.CHARACTER),
        ("MD Title", WD_STYLE_TYPE.TABLE),
        ("Footnote Reference", WD_STYLE_TYPE.PARAGRAPH),
    ],
)
@pytest.mark.parametrize("preserve", [False, True])
@pytest.mark.parametrize("recover", [False, True])
def test_conflicting_canonical_template_style_types_are_fatal(
    tmp_path, name, kind, preserve, recover
):
    document = Document()
    if name in document.styles:
        document.styles[name].delete()
    document.styles.add_style(name, kind)
    template = tmp_path / "company.docx"
    document.save(template)
    original = template.read_bytes()
    source = tmp_path / "report.md"
    source.write_text("Body.", encoding="utf-8")
    output = source.with_suffix(".docx")
    output.write_bytes(b"previous output")
    config = RenderConfig(template=template, preserve_template_styles=preserve, recover=recover)
    with pytest.raises(MddocxError) as caught:
        Compiler(config).compile_file(source, output)
    assert caught.value.diagnostic.code == "TEMPLATE402"
    assert name in caught.value.diagnostic.message
    assert caught.value.diagnostic.source_file == str(template.resolve())
    assert caught.value.diagnostic.remediation
    assert template.read_bytes() == original
    assert output.read_bytes() == b"previous output"
    with pytest.raises(MddocxError) as verification_error:
        Compiler(config).verify(source, Compiler().compile_string("Body.").output_bytes)
    assert verification_error.value.diagnostic.code == "TEMPLATE402"
    assert verification_error.value.diagnostic.source_file == str(template.resolve())


def test_valid_paragraph_mappings_keep_unrelated_character_and_table_styles(tmp_path):
    template = Document()
    template.styles.add_style("Company Body", WD_STYLE_TYPE.PARAGRAPH)
    template.styles.add_style("Company Token", WD_STYLE_TYPE.CHARACTER)
    template.styles.add_style("Company Grid", WD_STYLE_TYPE.TABLE)
    path = tmp_path / "company.docx"
    template.save(path)
    config = RenderConfig(template=path)
    config.style_map.mapping["MD Normal"] = "Company Body"
    result = Compiler(config).compile_string("Body with a note.[^a]\n\n[^a]: Note.")
    actual = Document(BytesIO(result.output_bytes))
    assert actual.paragraphs[0].style.name == "Company Body"
    assert actual.styles["Company Token"].type == WD_STYLE_TYPE.CHARACTER
    assert actual.styles["Company Grid"].type == WD_STYLE_TYPE.TABLE
    assert actual.styles["Footnote Reference"].type == WD_STYLE_TYPE.CHARACTER


def test_missing_style_warning_still_falls_back_to_the_canonical_style(tmp_path):
    config = RenderConfig()
    config.style_map.mapping["MD Normal"] = "Absent style"
    config.style_map.missing = "warning"
    result = Compiler(config).compile_string("Body.")
    assert [d.code for d in result.diagnostics] == ["TEMPLATE201"]
    assert Document(BytesIO(result.output_bytes)).paragraphs[0].style.name == "MD Normal"
    source = tmp_path / "report.md"
    source.write_text("Body.", encoding="utf-8")
    verification = Compiler(config).verify(source, result.output_bytes)
    assert verification.ok
    assert [d.code for d in verification.diagnostics] == ["TEMPLATE201"]


@pytest.mark.parametrize("jobs", [1, 2])
def test_batch_style_type_errors_keep_per_file_diagnostics_and_previous_outputs(tmp_path, jobs):
    sources = [tmp_path / "first.md", tmp_path / "second.md"]
    output = tmp_path / "output"
    output.mkdir()
    for source in sources:
        source.write_text("Body.", encoding="utf-8")
        (output / source.with_suffix(".docx").name).write_bytes(b"previous output")
    config = RenderConfig()
    config.style_map.mapping["MD Normal"] = "Strong"
    results = render_many(sources, output, config=config, jobs=jobs)
    assert [result.input_path for result in results] == sources
    assert all(not result.ok for result in results)
    assert all(any(d.code == "TEMPLATE402" for d in result.diagnostics) for result in results)
    assert all(
        (output / source.with_suffix(".docx").name).read_bytes() == b"previous output"
        for source in sources
    )


def test_project_does_not_reuse_cached_output_from_before_style_type_validation(
    tmp_path, monkeypatch
):
    import mddocx.project as project
    import mddocx.styles.default as styles

    document = Document()
    document.styles.add_style("MD Code", WD_STYLE_TYPE.CHARACTER)
    document.save(tmp_path / "company.docx")
    (tmp_path / "main.md").write_text("Body.", encoding="utf-8")
    manifest = tmp_path / "mddocx.yml"
    manifest.write_text(
        "version: 1\nsources: [main.md]\nrender:\n  template: company.docx\n", encoding="utf-8"
    )
    with monkeypatch.context() as legacy:
        legacy.setattr(project, "_PROJECT_ENGINE_VERSION", "mddocx-project-v37")
        legacy.setattr(styles, "_require_style_type", lambda *args, **kwargs: None)
        old = build_project(manifest)
        assert build_project(manifest).skipped
    previous_output = old.output_path.read_bytes()
    state = tmp_path / ".mddocx" / "build-state.json"
    previous_state = state.read_bytes()
    for _ in range(2):
        with pytest.raises(MddocxError) as caught:
            build_project(manifest)
        assert caught.value.diagnostic.code == "TEMPLATE402"
        assert old.output_path.read_bytes() == previous_output
        assert state.read_bytes() == previous_state


def test_capabilities_publish_style_mapping_diagnostics(capsys):
    assert main(["capabilities", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    catalog = {diagnostic["code"]: diagnostic for diagnostic in report["diagnostics"]}
    for code, severity in [
        ("TEMPLATE201", "warning"),
        ("TEMPLATE401", "error"),
        ("TEMPLATE402", "error"),
    ]:
        assert catalog[code]["severities"] == [severity]
        assert catalog[code]["remediations"]


@pytest.mark.parametrize("policy", ["error", "warning"])
def test_missing_mapping_diagnostics_identify_the_template_in_conversion_and_verification(
    tmp_path, policy
):
    template = tmp_path / "company.docx"
    Document().save(template)
    source = tmp_path / "report.md"
    source.write_text("Body.", encoding="utf-8")
    config = RenderConfig(template=template)
    config.style_map.mapping["MD Normal"] = "Missing style"
    config.style_map.missing = policy
    compiler = Compiler(config)
    if policy == "error":
        for action in [
            lambda: compiler.compile_string("Body."),
            lambda: compiler.verify(source, Compiler().compile_string("Body.").output_bytes),
        ]:
            with pytest.raises(MddocxError) as caught:
                action()
            assert caught.value.diagnostic.code == "TEMPLATE401"
            assert caught.value.diagnostic.source_file == str(template.resolve())
    else:
        output = compiler.compile_string("Body.")
        verified = compiler.verify(source, output.output_bytes)
        for result in [output, verified]:
            (diagnostic,) = result.diagnostics
            assert diagnostic.code == "TEMPLATE201"
            assert diagnostic.source_file == str(template.resolve())


@pytest.mark.parametrize("kind", [WD_STYLE_TYPE.CHARACTER, WD_STYLE_TYPE.TABLE])
def test_paragraph_headings_ignore_outline_properties_on_other_style_types(tmp_path, kind):
    template = Document()
    parent = template.styles.add_style("Wrong Base", kind)
    get_or_add(parent.element.get_or_add_pPr(), "w:outlineLvl").set(qn("w:val"), "0")
    heading = template.styles.add_style("MD Heading 1", WD_STYLE_TYPE.PARAGRAPH)
    heading.base_style = parent
    path = tmp_path / "company.docx"
    template.save(path)
    original = path.read_bytes()
    source = tmp_path / "report.md"
    source.write_text("# Required heading", encoding="utf-8")
    compiler = Compiler(RenderConfig(template=path))
    output = compiler.compile_file(source, source.with_suffix(".docx"))
    paragraph = Document(BytesIO(output.output_bytes)).paragraphs[0]
    assert paragraph._p.find(f"{qn('w:pPr')}/{qn('w:outlineLvl')}").get(qn("w:val")) == "0"
    assert {f.code for f in compiler.verify(source, output.output_bytes).findings} == {"VERIFY304"}
    assert path.read_bytes() == original


def test_project_rebuilds_heading_output_with_a_nonparagraph_style_base(tmp_path, monkeypatch):
    from importlib import import_module
    import mddocx.project as project

    renderer = import_module("mddocx.render.renderer")
    template = Document()
    get_or_add(template.styles["Strong"].element.get_or_add_pPr(), "w:outlineLvl").set(
        qn("w:val"), "0"
    )
    template.styles.add_style("MD Heading 1", WD_STYLE_TYPE.PARAGRAPH).base_style = template.styles[
        "Strong"
    ]
    template.save(tmp_path / "company.docx")
    (tmp_path / "main.md").write_text("# Required heading", encoding="utf-8")
    manifest = tmp_path / "mddocx.yml"
    manifest.write_text(
        "version: 1\nsources: [main.md]\nrender:\n  template: company.docx\n", encoding="utf-8"
    )
    with monkeypatch.context() as legacy:
        legacy.setattr(project, "_PROJECT_ENGINE_VERSION", "mddocx-project-v37")
        legacy.setattr(renderer, "paragraph_outline_level", lambda paragraph: 0)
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
        == "0"
    )
    assert build_project(manifest).skipped


@pytest.mark.parametrize("verify", [False, True])
def test_cli_reports_invalid_template_style_types_as_json_errors(tmp_path, capsys, verify):
    template = Document()
    template.styles.add_style("MD Code", WD_STYLE_TYPE.CHARACTER)
    path = tmp_path / "company.docx"
    template.save(path)
    source = tmp_path / "report.md"
    source.write_text("Body.", encoding="utf-8")
    output = source.with_suffix(".docx")
    previous = Compiler().compile_string("Body.").output_bytes
    output.write_bytes(previous)
    arguments = (
        ["verify", str(source), str(output)] if verify else [str(source), "-o", str(output)]
    ) + ["--template", str(path), "--json"]
    assert main(arguments) == 2
    captured = capsys.readouterr()
    report = json.loads(captured.out)
    if verify:
        diagnostic = report["error"]
    else:
        diagnostic = next(
            d
            for result in report["results"]
            for d in result["diagnostics"]
            if d["code"] == "TEMPLATE402"
        )
    assert diagnostic["code"] == "TEMPLATE402"
    assert diagnostic["source_file"] == str(path.resolve())
    assert diagnostic["remediation"]
    assert "Traceback" not in captured.err
    assert output.read_bytes() == previous


@pytest.mark.parametrize(
    ("problem", "code"), [("missing", "CONFIG301"), ("suffix", "CONFIG302"), ("invalid", "DOCX401")]
)
@pytest.mark.parametrize("validate_output", [False, True])
def test_verification_rejects_invalid_expected_templates_before_content_comparison(
    tmp_path, problem, code, validate_output
):
    source = tmp_path / "report.md"
    source.write_text("Body.", encoding="utf-8")
    actual = Compiler().compile_string("Body.").output_bytes
    path = tmp_path / ("company.txt" if problem == "suffix" else "company.docx")
    if problem != "missing":
        path.write_bytes(actual if problem == "suffix" else b"not a DOCX")
    config = RenderConfig(template=path)
    config.validation.validate_output = validate_output
    with pytest.raises(MddocxError) as caught:
        Compiler(config).verify(source, actual)
    assert caught.value.diagnostic.code == code
    assert caught.value.diagnostic.source_file == str(path.resolve())
