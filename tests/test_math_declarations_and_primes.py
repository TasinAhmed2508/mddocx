from io import BytesIO
from importlib import import_module
from types import SimpleNamespace

from docx import Document
from docx.oxml.ns import qn
import pytest

from mddocx import Compiler
from mddocx.math.converter import DefaultMathConverter
from mddocx.math.latex import UnsupportedLatexError
from mddocx.math.normalize import normalize_equation


def _basic():
    converter = DefaultMathConverter(sidecar=SimpleNamespace(available=False))
    converter._external = None
    return converter


@pytest.mark.parametrize("basic", [False, True])
@pytest.mark.parametrize(
    "source,upright,italic",
    [
        (r"\rm ABC+x", "ABCx", ""),
        (r"a{\rm BC}d", "BC", "ad"),
        (r"{\rm A{B}C}x", "ABC", "x"),
        (r"\rm A\mathit{B}C", "AC", "B"),
        (r"\mathrm{AB}C", "AB", "C"),
    ],
)
def test_roman_declarations_and_explicit_font_arguments_keep_tex_scope(
    basic, source, upright, italic
):
    result = (_basic() if basic else DefaultMathConverter()).convert(source)
    assert result.normalized_text == source
    styles = {}
    for run in result.omml.iter(qn("m:r")):
        text = "".join(node.text or "" for node in run.iter(qn("m:t")))
        style = run.find(f"{qn('m:rPr')}/{qn('m:sty')}")
        for char in text:
            if char.isalpha():
                styles[char] = style.get(qn("m:val")) if style is not None else "i"
    assert all(styles[char] == "p" for char in upright)
    assert all(styles[char] == "i" for char in italic)
    assert normalize_equation(source).repairs == ()


@pytest.mark.parametrize(
    "source,tag,base,sub,sup,tail",
    [
        ("f'(x)", "sSup", "f", "", "′", "(x)"),
        ("x''", "sSup", "x", "", "″", ""),
        ("x'''", "sSup", "x", "", "‴", ""),
        ("x''''", "sSup", "x", "", "⁗", ""),
        ("x'''''", "sSup", "x", "", "′′′′′", ""),
        ("x' '", "sSup", "x", "", "″", ""),
        ("x'_i", "sSubSup", "x", "i", "′", ""),
        ("x_i'", "sSubSup", "x", "i", "′", ""),
        ("x_i'''", "sSubSup", "x", "i", "‴", ""),
        ("x'^2", "sSup", "x", "", "′2", ""),
        ("x_1'^{n+1}", "sSubSup", "x", "1", "′n+1", ""),
        ("(x+1)'", "sSup", "(x+1)", "", "′", ""),
        ("'x", "sSup", "", "", "′", "x"),
    ],
)
def test_basic_derivative_primes_remain_superscripts_on_their_base(
    source, tag, base, sub, sup, tail
):
    result = _basic().convert(source)
    assert result.engine == "mddocx-basic" and result.semantic_valid
    script = result.omml[0]
    assert script.tag == qn("m:" + tag)
    assert "".join(script.find(qn("m:e")).itertext()) == base
    if sub:
        assert "".join(script.find(qn("m:sub")).itertext()) == sub
    assert "".join(script.find(qn("m:sup")).itertext()) == sup
    assert "".join(text for node in list(result.omml)[1:] for text in node.itertext()) == tail


@pytest.mark.parametrize("source", ["x^2'", "x'^{2}'", "x'_i^2", "x_i'^{2}^3"])
def test_prime_and_explicit_exponents_cannot_silently_create_double_scripts(source):
    with pytest.raises(UnsupportedLatexError, match="double exponent|Double subscripts"):
        _basic().convert(source)


@pytest.mark.parametrize("source", ["x_'", "x_''", "x^'", "x^''", r"\frac'1"])
def test_bare_prime_cannot_create_an_empty_required_script_or_fraction_argument(source):
    with pytest.raises(UnsupportedLatexError, match="prime used as a LaTeX argument"):
        _basic().convert(source)


@pytest.mark.parametrize("source", ["x_^2", "x^^2", "x__2", "x^_2", r"\frac^2", r"\sqrt_2"])
def test_basic_rejects_script_markers_in_required_argument_positions(source):
    with pytest.raises(UnsupportedLatexError, match="Expected LaTeX argument, found script marker"):
        _basic().convert(source)


@pytest.mark.parametrize("source", ["x^{y^2}", "x_{i_j}", "x^{2}_i", "x'_{i}"])
def test_valid_grouped_scripts_remain_native_across_primary_and_basic(source):
    for converter in (DefaultMathConverter(), _basic()):
        result = converter.convert(source)
        assert result.structural_valid and result.semantic_valid


def test_prime_inside_text_remains_literal_and_explicit_prime_command_is_not_rescripted():
    assert "".join(_basic().convert(r"\text{it's literal}").omml.itertext()) == "it's literal"
    assert not list(_basic().convert(r"x\prime").omml.iter(qn("m:sSup")))


@pytest.mark.parametrize("source", [r"x\rm^2", r"x\rm_i", r"x\rm'"])
def test_basic_does_not_move_a_script_across_a_font_declaration(source):
    with pytest.raises(
        UnsupportedLatexError, match="font declaration between a base and its script"
    ):
        _basic().convert(source)


def test_native_renderer_keeps_basic_derivatives_and_source_preserving_failures(monkeypatch):
    renderer = import_module("mddocx.render.renderer")
    monkeypatch.setattr(renderer, "DefaultMathConverter", lambda **kwargs: _basic())
    result = Compiler().compile_string("Before $f'(x)$ and $x_i'''$.\n\nInvalid $x^2'$ after.")
    document = Document(BytesIO(result.output_bytes))
    equations = list(document.element.iter(qn("m:oMath")))
    assert ["".join(node.itertext()) for node in equations] == ["f′(x)", "xi‴"]
    assert document.paragraphs[1].text == "Invalid x^2' after."
    assert len(result.diagnostics) == 1 and result.diagnostics[0].code == "MATH201"
