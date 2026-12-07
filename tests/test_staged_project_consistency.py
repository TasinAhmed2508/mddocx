from io import BytesIO
from types import SimpleNamespace
import json

from docx import Document as WordDocument
import pytest

from mddocx import (
    Compiler,
    MarkdownWord,
    PluginConfig,
    RenderConfig,
    build_project,
    compile_project,
)
from mddocx.ast.block import Paragraph
from mddocx.ast.inline import Text
from mddocx.cli import main


class AppendNote:
    def transform_document(self, document):
        document.children.append(Paragraph(children=[Text(text="Extension note.")]))


def _text(blob):
    return [paragraph.text for paragraph in WordDocument(BytesIO(blob)).paragraphs]


def _project(tmp_path, markdown):
    (tmp_path / "mddocx.yml").write_text(
        "version: 1\nsources: [report.md]\noutput: build/report.docx\n", encoding="utf-8"
    )
    (tmp_path / "report.md").write_text(markdown, encoding="utf-8")
    return tmp_path


def test_staged_document_transform_matches_direct_and_raw_ast_conversion():
    config = RenderConfig(extensions=(AppendNote(),))
    compiler = Compiler(config)
    direct = compiler.compile_string("Body.")
    parsed = compiler.parse_string("Body.")
    normalized = compiler.normalize(parsed.document)
    assert len(normalized.document.children) == 2
    planned = compiler.plan(normalized.document)
    for _ in range(2):
        staged = compiler.render(planned.document)
        assert _text(staged.output_bytes) == ["Body.", "Extension note."]
        assert staged.output_bytes == direct.output_bytes
    assert len(normalized.document.children) == 2
    raw = MarkdownWord(config).render_ast(compiler.parse_string("Body.").document)
    assert _text(raw) == ["Body.", "Extension note."]


@pytest.mark.parametrize(
    "opening,inside,closing",
    [
        ("````text", "```", "````"),
        ("~~~~text", "~~~", "~~~~~"),
        ("```text", "```still-code", "```"),
        ("~~~text", "~~~still-code", "~~~"),
        ("```text", "~~~~", "```"),
    ],
)
def test_include_inside_code_remains_literal_until_a_valid_matching_close(
    tmp_path, opening, inside, closing
):
    markdown = (
        f"{opening}\nCode sample.\n{inside}\n@include hidden.md\n{closing}\n\n@include visible.md\n"
    )
    root = _project(tmp_path, markdown)
    (root / "hidden.md").write_text("MUST STAY OUT", encoding="utf-8")
    (root / "visible.md").write_text("Visible appendix.", encoding="utf-8")
    compiled = compile_project(root)
    assert compiled.include_count == 1
    assert (root / "hidden.md").resolve() not in compiled.dependencies
    result = build_project(root)
    paragraphs = _text(result.output_path.read_bytes())
    assert "Visible appendix." in paragraphs
    assert "MUST STAY OUT" not in paragraphs
    assert any("@include hidden.md" in text for text in paragraphs)


def test_project_named_plugin_configures_parsing_and_transforms_once(tmp_path, monkeypatch):
    class LiteralEmphasis(AppendNote):
        def configure_markdown(self, markdown):
            markdown.disable("emphasis")

    class Entries(list):
        def select(self, **kwargs):
            return self

    loads = []

    def load():
        loads.append(True)
        return LiteralEmphasis

    monkeypatch.setattr(
        "mddocx.extensions.discovery.metadata.entry_points",
        lambda: Entries([SimpleNamespace(name="literal-emphasis", load=load)]),
    )
    config = RenderConfig(plugins=PluginConfig(names=("literal-emphasis",)))
    direct = Compiler(config).compile_string("*literal*")
    loads.clear()
    root = _project(tmp_path, "*literal*")
    result = build_project(root, config=config)
    assert (
        _text(result.output_path.read_bytes())
        == _text(direct.output_bytes)
        == ["*literal*", "Extension note."]
    )
    assert loads == [True]
    assert config.plugins.names == ("literal-emphasis",) and config.extensions == ()


def test_tab_indented_include_is_a_code_example(tmp_path):
    root = _project(tmp_path, "\t@include hidden.md\n\n@include visible.md\n")
    (root / "hidden.md").write_text("MUST STAY OUT", encoding="utf-8")
    (root / "visible.md").write_text("Visible appendix.", encoding="utf-8")
    compiled = compile_project(root)
    assert compiled.include_count == 1
    assert (root / "hidden.md").resolve() not in compiled.dependencies
    paragraphs = _text(build_project(root).output_path.read_bytes())
    assert "@include hidden.md" in paragraphs and "MUST STAY OUT" not in paragraphs


@pytest.mark.parametrize("command", ["inspect", "clean"])
@pytest.mark.parametrize("as_json", [False, True])
def test_metadata_invalid_utf8_returns_actionable_error_without_writing(
    tmp_path, capsys, command, as_json
):
    source = tmp_path / "invalid.md"
    source.write_bytes(b"\xff\xfe\xff")
    output = tmp_path / "clean.md"
    output.write_text("Previous content", encoding="utf-8")
    args = ["metadata", command, str(source)]
    if command == "clean":
        args += ["-o", str(output)]
    if as_json:
        args += ["--json"]
    assert main(args) == 2
    captured = capsys.readouterr()
    if as_json:
        error = json.loads(captured.out)["error"]
        assert error["code"] == "SOURCE402" and error["source_file"] == str(source)
        assert "UTF-8" in error["remediation"]
    else:
        assert "SOURCE402" in captured.err and "UTF-8" in captured.err
    assert source.read_bytes() == b"\xff\xfe\xff"
    assert output.read_text(encoding="utf-8") == "Previous content"


def test_metadata_clean_write_failure_returns_error_and_keeps_previous_file(
    tmp_path, capsys, monkeypatch
):
    source = tmp_path / "input.md"
    source.write_text("# Report\n", encoding="utf-8")
    output = tmp_path / "clean.md"
    output.write_text("Previous content", encoding="utf-8")

    def denied(path, data):
        raise PermissionError("Permission denied for cleaned Markdown")

    monkeypatch.setattr("mddocx.cli.atomic_write_bytes", denied)
    assert main(["metadata", "clean", str(source), "-o", str(output), "--json"]) == 2
    assert "Permission denied" in json.loads(capsys.readouterr().out)["error"]["message"]
    assert output.read_text(encoding="utf-8") == "Previous content"
