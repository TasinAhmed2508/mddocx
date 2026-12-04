import json
from io import BytesIO

from docx import Document
import pytest

from mddocx import Compiler, RenderConfig, render_many
from mddocx.bibliography import BibliographyDatabase
from mddocx.cli import main
from mddocx.diagnostics import MddocxError


@pytest.mark.parametrize("shape", ["array", "mapping", "single", "id-mapping"])
def test_csl_json_entry_shapes_preserve_literal_authors_and_zero_ids(tmp_path, shape):
    entry = {
        "id": 0,
        "title": "Guidance",
        "author": [{"literal": "World Health Organization"}],
        "issued": {"date-parts": [[2020]]},
    }
    data = [entry] if shape == "array" else {"work": entry} if shape == "mapping" else entry
    if shape == "id-mapping":
        data = {"id": entry}
    source = tmp_path / "refs.json"
    source.write_text(json.dumps(data), encoding="utf-8")
    database = BibliographyDatabase.load(source)
    assert database.cite(["0"]) == "(World Health Organization, 2020)"
    assert database.formatted_entries()[0][1] == "World Health Organization (2020). Guidance."


def test_literal_organization_author_survives_local_csl_conversion_and_verification(tmp_path):
    bibliography = tmp_path / "refs.json"
    bibliography.write_text(
        json.dumps([{"id": "org", "author": [{"literal": "World Health Organization"}]}]),
        encoding="utf-8",
    )
    style = tmp_path / "names.csl"
    style.write_text(
        '<style xmlns="http://purl.org/net/xbiblio/csl" version="1.0" class="in-text">'
        "<info><title>Names</title><id>urn:test:names</id></info>"
        '<citation><layout><names variable="author"><name/></names></layout></citation>'
        '<bibliography><layout><names variable="author"><name/></names></layout></bibliography>'
        "</style>",
        encoding="utf-8",
    )
    config = RenderConfig()
    config.citations.bibliography = bibliography
    config.citations.style_file = style
    config.citations.auto_bibliography = True
    compiler = Compiler(config)
    source = tmp_path / "main.md"
    source.write_text("Read [@org].", encoding="utf-8")
    result = compiler.compile_file(source, source.with_suffix(".docx"))
    assert [p.text for p in Document(BytesIO(result.output_bytes)).paragraphs] == [
        "Read World Health Organization.",
        "References",
        "World Health Organization",
    ]
    assert compiler.verify(source, result.output_bytes).ok


@pytest.mark.parametrize(
    "optional",
    [{}, {"author": None, "issued": None}, {"author": [{}], "issued": {"date-parts": None}}],
)
def test_optional_csl_names_and_dates_do_not_create_empty_author_failures(tmp_path, optional):
    source = tmp_path / "refs.json"
    source.write_text(json.dumps([{"id": "work", "title": "Title", **optional}]), encoding="utf-8")
    assert BibliographyDatabase.load(source).cite(["work"]) == "(work, n.d.)"


@pytest.mark.parametrize(
    "data",
    [
        False,
        4,
        "text",
        ["entry"],
        [{}],
        [{"id": True}],
        [{"id": ""}],
        [{"id": "a"}, {"id": "a"}],
        [{"id": "a", "author": "Name"}],
        [{"id": "a", "author": {}}],
        [{"id": "a", "author": ["Name"]}],
        [{"id": "a", "issued": "2020"}],
        [{"id": "a", "issued": {"date-parts": [2020]}}],
        [{"id": "a", "issued": {"date-parts": False}}],
    ],
)
def test_invalid_csl_json_has_a_located_actionable_diagnostic(tmp_path, data):
    source = tmp_path / "invalid.json"
    source.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(MddocxError) as error:
        BibliographyDatabase.load(source)
    diagnostic = error.value.diagnostic
    assert diagnostic.code == "CITE202" and diagnostic.source_file == str(source)
    assert diagnostic.remediation and "CSL-JSON" in diagnostic.message


def test_json_syntax_error_reports_its_line(tmp_path):
    source = tmp_path / "broken.json"
    source.write_text('[\n{"id": "a"},\ninvalid\n]', encoding="utf-8")
    with pytest.raises(MddocxError) as error:
        BibliographyDatabase.load(source)
    assert (error.value.diagnostic.code, error.value.diagnostic.line) == ("CITE202", 3)


@pytest.mark.parametrize("recover", [False, True])
def test_invalid_bibliography_is_fatal_and_preserves_previous_output(tmp_path, capsys, recover):
    source = tmp_path / "main.md"
    source.write_text("Read [@work].", encoding="utf-8")
    bibliography = tmp_path / "refs.json"
    bibliography.write_text('[{"id": "work", "title": "Original"}]', encoding="utf-8")
    output = source.with_suffix(".docx")
    config = RenderConfig(recover=recover)
    config.citations.bibliography = bibliography
    config.citations.auto_bibliography = True
    compiler = Compiler(config)
    previous = compiler.compile_file(source, output).output_bytes
    bibliography.write_text('[{"id": "work", "author": ["broken"]}]', encoding="utf-8")
    with pytest.raises(MddocxError, match="CITE202"):
        compiler.compile_file(source, output)
    assert output.read_bytes() == previous
    args = [
        str(source),
        "-o",
        str(output),
        "--bibliography",
        str(bibliography),
        "--auto-bibliography",
        "--json",
    ]
    if recover:
        args.append("--recover")
    assert main(args) == 2
    payload = json.loads(capsys.readouterr().out)
    assert "CITE202" in json.dumps(payload) and "INTERNAL500" not in json.dumps(payload)
    assert output.read_bytes() == previous
    assert (
        main(["verify", str(source), str(output), "--bibliography", str(bibliography), "--json"])
        == 2
    )
    assert "CITE202" in capsys.readouterr().out
    assert (
        main(
            ["link-check", str(source), "--bibliography", str(bibliography), "--json", "--offline"]
        )
        == 2
    )
    assert "CITE202" in capsys.readouterr().out
    results = render_many([source], tmp_path / "batch", config)
    assert not results[0].ok and any(item.code == "CITE202" for item in results[0].diagnostics)


def test_project_rejects_old_cached_bibliography_with_duplicate_ids(tmp_path, monkeypatch):
    import mddocx.project as project

    (tmp_path / "refs.json").write_text('[{"id": "work"}, {"id": "work"}]', encoding="utf-8")
    (tmp_path / "main.md").write_text("Read [@work].", encoding="utf-8")
    manifest = tmp_path / "mddocx.yml"
    manifest.write_text(
        "version: 1\nsources: [main.md]\nrender:\n  bibliography: refs.json\n  auto_bibliography: true\n",
        encoding="utf-8",
    )
    original = BibliographyDatabase._from_csl_json.__func__
    with monkeypatch.context() as legacy:
        legacy.setattr(project, "_PROJECT_ENGINE_VERSION", "mddocx-project-v32")
        legacy.setattr(
            BibliographyDatabase,
            "_from_csl_json",
            classmethod(lambda cls, data: original(cls, data[:1])),
        )
        before = project.build_project(manifest)
        assert project.build_project(manifest).skipped
    previous = before.output_path.read_bytes()
    with pytest.raises(MddocxError, match="CITE202"):
        project.build_project(manifest)
    assert before.output_path.read_bytes() == previous
    assert Document(before.output_path).paragraphs[0].text
