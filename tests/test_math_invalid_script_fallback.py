from io import BytesIO
from types import SimpleNamespace

from docx import Document
from docx.oxml.ns import qn
import pytest

from mddocx import Compiler, RenderConfig
from mddocx.diagnostics import MddocxError
from mddocx.math.converter import DefaultMathConverter
from mddocx.math.latex import UnsupportedLatexError
from mddocx.math.preflight import inspect_math
from mddocx.math.sidecar import MathJaxSidecar, MathJaxSidecarError


@pytest.mark.parametrize(
    "message",
    [
        "Double exponent: use braces to clarify",
        "Double subscripts: use braces to clarify",
        "Prime causes double exponent: use braces to clarify",
        "Missing open brace for subscript",
        "Missing open brace for superscript",
    ],
)
def test_known_invalid_scripts_cannot_reach_a_more_permissive_parser(message):
    def sidecar_error(*args):
        raise MathJaxSidecarError(message)

    def must_not_run(*args, **kwargs):
        pytest.fail("Invalid script was offered to another conversion engine")

    converter = DefaultMathConverter(sidecar=SimpleNamespace(available=True, convert=sidecar_error))
    converter._external = must_not_run
    converter._fallback.convert = must_not_run
    with pytest.raises(UnsupportedLatexError, match=message):
        converter.convert("x'_i^2")


@pytest.mark.parametrize(
    "message", ["MathJax sidecar failed: timeout", "Undefined control sequence \\custom"]
)
def test_runtime_and_engine_specific_failures_still_allow_native_fallback(message):
    def sidecar_error(*args):
        raise MathJaxSidecarError(message)

    converter = DefaultMathConverter(sidecar=SimpleNamespace(available=True, convert=sidecar_error))
    converter._external = lambda *args, **kwargs: (
        '<math xmlns="http://www.w3.org/1998/Math/MathML"><mi>x</mi></math>'
    )
    result = converter.convert("x")
    assert result.engine == "latex2mathml" and result.semantic_valid
    assert result.warnings == (f"mathjax-sidecar: {message}",)


@pytest.mark.parametrize(
    "source", ["x'_i^2", "x_i'_j", "x^2'", "x_i_j", "x^i^j", "x_^2", "x^^2", "x__2", "x^_2"]
)
def test_actual_mathjax_script_errors_remain_errors_in_normal_and_batched_conversion(source):
    sidecar = MathJaxSidecar()
    if not sidecar.available:
        pytest.skip("MathJax runtime is unavailable")
    converter = DefaultMathConverter(sidecar=sidecar)
    converter.prepare_batch([(source, False), ("y^2", False)])
    with pytest.raises(UnsupportedLatexError, match="Double|double|Missing open brace"):
        converter.convert(source)
    valid = converter.convert("y^2")
    assert valid.engine == "mathjax-sidecar" and "".join(valid.omml.itertext()) == "y2"


@pytest.mark.parametrize("expression", ["x'_i^2", "x_^2", "x^^2", "x__2", "x^_2"])
def test_invalid_script_diagnostics_preserve_source_and_previous_strict_output(
    tmp_path, expression
):
    if not MathJaxSidecar().available:
        pytest.skip("MathJax runtime is unavailable")
    source = tmp_path / "scripts.md"
    source.write_text(
        f"# Report\n\nBefore ${expression}$ after.\n\nValid $y^2$.\n", encoding="utf-8"
    )
    output = source.with_suffix(".docx")
    compiler = Compiler()
    result = compiler.compile_file(source, output)
    document = Document(BytesIO(result.output_bytes))
    assert document.paragraphs[1].text == f"Before {expression} after."
    assert len(list(document.element.iter(qn("m:oMath")))) == 1
    (diagnostic,) = result.diagnostics
    assert (diagnostic.code, diagnostic.source_file, diagnostic.line) == ("MATH201", str(source), 3)
    preflight = inspect_math(source.read_text(encoding="utf-8"))
    assert not preflight.ok and preflight.native == 1 and preflight.fallbacks == 1
    config = RenderConfig()
    config.math_failure.mode = "error"
    with pytest.raises(MddocxError, match="MATH201"):
        Compiler(config).compile_file(source, output)
    assert output.read_bytes() == result.output_bytes
