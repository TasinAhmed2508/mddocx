from io import BytesIO
from types import SimpleNamespace

from docx import Document
from docx.oxml.ns import qn
from lxml import etree
import pytest

from mddocx import Compiler, RenderConfig, build_project
from mddocx.diagnostics import MddocxError
from mddocx.math.converter import DefaultMathConverter
from mddocx.math.latex import BasicLatexToMathML, UnsupportedLatexError
from mddocx.math.preflight import inspect_math
from mddocx.math.validation import OMML_NS


def _basic():
    converter = DefaultMathConverter(sidecar=SimpleNamespace(available=False))
    converter._external = None
    return converter


@pytest.mark.parametrize(
    "source,tag,argument,tail",
    [
        ("x^12", "sSup", "1", "2"),
        ("x_12", "sSub", "1", "2"),
        ("x^1.2", "sSup", "1", ".2"),
        ("x^.2", "sSup", ".", "2"),
        ("x_1.2", "sSub", "1", ".2"),
        ("x^{12}", "sSup", "12", ""),
        ("x_{12}", "sSub", "12", ""),
        ("x^{1.2}", "sSup", "1.2", ""),
    ],
)
def test_basic_numeric_scripts_preserve_single_tokens_and_explicit_groups(
    source, tag, argument, tail
):
    result = _basic().convert(source)
    assert result.engine == "mddocx-basic" and result.semantic_valid
    root = result.omml
    script = root[0]
    assert script.tag == qn("m:" + tag)
    assert "".join(script[0].itertext()) == "x"
    assert "".join(script[1].itertext()) == argument
    assert "".join(text for node in list(root)[1:] for text in node.itertext()) == tail


@pytest.mark.parametrize("source", ["x_i_j", "x^i^j", "x_i^j_k", "x^i_j^k"])
def test_basic_duplicate_scripts_cannot_silently_replace_content(source):
    with pytest.raises(UnsupportedLatexError, match="Double subscripts or superscripts"):
        _basic().convert(source)


@pytest.mark.parametrize("source", ["x_{i_j}", "{x_i}_j", "x^{i^j}", "{x^i}^j"])
def test_explicitly_grouped_nested_scripts_remain_editable(source):
    result = _basic().convert(source)
    assert result.semantic_valid
    assert {"x", "i", "j"}.issubset(set(result.omml.itertext()))
    assert len(result.omml.xpath(".//m:sSub | .//m:sSup", namespaces={"m": OMML_NS})) == 2


@pytest.mark.parametrize(
    "source,expected_tags,expected_text",
    [
        (r"\lim_{x\to0} f", ["limLow"], ["lim", "x", "→", "0"]),
        (r"\lim^{n} f", ["limUpp"], ["lim", "n"]),
        (r"\lim_{x\to0}^{n} f", ["limUpp", "limLow"], ["lim", "x", "→", "0", "n"]),
    ],
)
def test_shared_limit_emitter_keeps_native_structure_order_and_contents(
    source, expected_tags, expected_text
):
    result = _basic().convert(source)
    limit = result.omml[0]
    assert [
        etree.QName(node).localname
        for node in limit.iter()
        if node.tag in {qn("m:limLow"), qn("m:limUpp")}
    ] == expected_tags
    assert list(limit.itertext()) == expected_text
    for node in limit.iter():
        if node.tag in {qn("m:limLow"), qn("m:limUpp")}:
            assert [child.tag for child in node] == [qn("m:e"), qn("m:lim")]


def test_duplicate_script_fallback_preserves_source_and_surrounding_document(tmp_path):
    source = tmp_path / "report.md"
    source.write_text("# Report\n\nBefore $x_i_j$ after.\n\nValid $x^2$.", encoding="utf-8")
    output = tmp_path / "report.docx"
    result = Compiler().compile_file(source, output)
    assert result.success and result.completed_with_fallbacks
    diagnostic = next(item for item in result.diagnostics if item.code == "MATH201")
    assert (diagnostic.source_file, diagnostic.line) == (str(source), 3)
    document = Document(BytesIO(result.output_bytes))
    assert document.paragraphs[1].text == "Before x_i_j after."
    assert len(list(document.element.iter(qn("m:oMath")))) == 1
    assert not inspect_math(source.read_text(encoding="utf-8")).ok
    config = RenderConfig()
    config.math_failure.mode = "error"
    with pytest.raises(MddocxError, match="MATH201"):
        Compiler(config).compile_file(source, output)
    assert output.read_bytes() == result.output_bytes


def test_previous_project_cache_cannot_keep_a_silently_changed_equation(tmp_path, monkeypatch):
    import mddocx.project as project

    (tmp_path / "main.md").write_text("Before $x_i_j$ after.", encoding="utf-8")
    manifest = tmp_path / "mddocx.yml"
    manifest.write_text("version: 1\nsources: [main.md]\n", encoding="utf-8")
    convert = BasicLatexToMathML.convert

    def previous_conversion(self, latex, *, display=False):
        if latex == "x_i_j":
            return '<math xmlns="http://www.w3.org/1998/Math/MathML"><msub><mi>x</mi><mi>j</mi></msub></math>'
        return convert(self, latex, display=display)

    with monkeypatch.context() as legacy:
        legacy.setenv("MDDOCX_MATHJAX_SIDECAR", str(tmp_path / "no-legacy-sidecar"))
        legacy.setattr(project, "_PROJECT_ENGINE_VERSION", "mddocx-project-v30")
        legacy.setattr(BasicLatexToMathML, "convert", previous_conversion)
        previous = build_project(manifest)
        assert not previous.diagnostics
        assert build_project(manifest).skipped
    updated = build_project(manifest)
    assert updated.built
    assert any(item.code == "MATH201" for item in updated.diagnostics)
    assert Document(updated.output_path).paragraphs[0].text == "Before x_i_j after."
    cached = build_project(manifest)
    assert cached.skipped and cached.diagnostics == updated.diagnostics
