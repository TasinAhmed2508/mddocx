from io import BytesIO
from types import SimpleNamespace

from docx import Document
from docx.oxml.ns import qn
import pytest

from mddocx import Compiler, RenderConfig
from mddocx.math.converter import DefaultMathConverter
from mddocx.math.normalize import normalize_equation
from mddocx.math.preflight import inspect_math


@pytest.mark.parametrize(
    "source,expected",
    [
        ("x % ignored identifier 999\n+1", "x +1"),
        ("x% unmatched braces {{{\r\n+1", "x+1"),
        ("x% ignored\r+1", "x+1"),
        (r"\alpha% control-word boundary" + "\nbeta", r"\alpha beta"),
        (r"\text{some% suppressed newline" + "\nword}", r"\text{someword}"),
        (r"50\%+x% ignored", r"50\%+x"),
        (r"x\\% newline command then comment" + "\n+1", r"x\\+1"),
        (r"x\\\%+1", r"x\\\%+1"),
        (
            "% explanation\n" + r"\newcommand{\value}{7}% definition" + "\n" + r"\value+1",
            "7+1",
        ),
    ],
)
def test_tex_comments_preserve_escapes_tokens_and_text_spacing(source, expected):
    assert normalize_equation(source).text == expected


@pytest.mark.parametrize("basic", [False, True])
def test_comments_cannot_force_correct_math_into_a_source_text_fallback(basic):
    converter = (
        DefaultMathConverter(sidecar=SimpleNamespace(available=False))
        if basic
        else DefaultMathConverter()
    )
    if basic:
        converter._external = None
    result = converter.convert("x % discarded words and 999\n+1", display=True)

    assert "".join(result.omml.itertext()) == "x+1"
    assert not result.warnings
    assert result.repairs == ("removed TeX comments",)
    assert result.semantic_valid
    if basic:
        assert result.engine == "mddocx-basic"


def test_preflight_and_native_document_agree_on_comment_semantics(tmp_path):
    source = tmp_path / "comments.md"
    source.write_text(
        "# Report\n\nBefore.\n\n$$\nx % not a variable: discarded 999\n+1\n$$\n\n"
        r"An actual percentage $50\%+x$." + "\n",
        encoding="utf-8",
    )
    preflight = inspect_math(source.read_text(encoding="utf-8"))
    assert preflight.ok and preflight.native == 2 and not preflight.fallbacks
    assert preflight.equations[0].status == "repaired"
    assert preflight.equations[0].normalized_text == "x +1"

    config = RenderConfig()
    config.math_failure.mode = "error"
    compiler = Compiler(config)
    result = compiler.compile_file(source, source.with_suffix(".docx"))
    assert result.success and not result.diagnostics
    document = Document(BytesIO(result.output_bytes))
    equations = list(document.element.iter(qn("m:oMath")))
    assert ["".join(equation.itertext()) for equation in equations] == ["x+1", "50%+x"]
    assert compiler.verify(source, result.output_bytes).ok
