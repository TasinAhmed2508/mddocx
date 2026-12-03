from __future__ import annotations

from pathlib import Path

from docx.enum.style import WD_STYLE_TYPE
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from mddocx.config import RenderConfig
from mddocx.diagnostics import Diagnostic, DiagnosticReporter, MddocxError
from mddocx.ooxml.sequence import get_or_add
from mddocx.ooxml.utils import builtin_heading_level
from .fonts import FontSlots
from .themes import get_theme

_HEADING_LEVELS = {f"MD Heading {level}": level - 1 for level in range(1, 7)}


def _require_style_type(
    style, kind, *, canonical: str | None = None, source_file: str | None = None
) -> None:
    if style.type == kind:
        return
    label = (
        f"Mapped template style '{style.name}' for '{canonical}'"
        if canonical
        else f"Template style '{style.name}'"
    )
    raise MddocxError(
        Diagnostic(
            "error",
            "TEMPLATE402",
            f"{label} requires type {kind}; found {style.type}.",
            source_file,
            remediation="Select a style of the required type, or correct/remove the conflicting style mapping or template definition.",
        )
    )


def _outline(style, level: int) -> None:
    ppr = style.element.get_or_add_pPr()
    get_or_add(ppr, "w:outlineLvl").set(qn("w:val"), str(level))


def _set_font(
    style, latin: str, east_asia: str | None = None, complex_script: str | None = None
) -> None:
    style.font.name = latin
    rfonts = get_or_add(style.element.get_or_add_rPr(), "w:rFonts")
    rfonts.set(qn("w:ascii"), latin)
    rfonts.set(qn("w:hAnsi"), latin)
    if east_asia:
        rfonts.set(qn("w:eastAsia"), east_asia)
    if complex_script:
        rfonts.set(qn("w:cs"), complex_script)


def _style_to_configure(
    styles, name: str, base: str | None, preserve: bool, *, kind=WD_STYLE_TYPE.PARAGRAPH
):
    if name in styles:
        style = styles[name]
        _require_style_type(style, kind)
        if preserve:
            return None
        for tag in ("w:pPr", "w:rPr"):
            previous = style.element.find(qn(tag))
            if previous is not None:
                style.element.remove(previous)
    else:
        style = styles.add_style(name, kind)
    style.base_style = styles[base] if base else None
    return style


def ensure_styles(document, config: RenderConfig) -> None:
    try:
        _ensure_styles(document, config)
    except MddocxError as exc:
        if (
            exc.diagnostic.code == "TEMPLATE402"
            and exc.diagnostic.source_file is None
            and config.template
        ):
            exc.diagnostic.source_file = str(Path(config.template).expanduser().resolve())
        raise


def _ensure_styles(document, config: RenderConfig) -> None:
    styles = document.styles
    theme = get_theme(config.theme)
    fonts = FontSlots.resolve(config, theme)
    body_font = fonts.body
    heading_font = fonts.headings
    code_font = fonts.code
    east_asia = fonts.east_asia
    complex_script = fonts.complex_script
    preserve = bool(config.template and config.preserve_template_styles)

    if (s := _style_to_configure(styles, "MD Normal", "Normal", preserve)) is not None:
        _set_font(s, body_font, east_asia, complex_script)
        s.font.size = Pt(theme.body_size_pt)
        s.paragraph_format.line_spacing = theme.line_spacing
        s.paragraph_format.space_after = Pt(theme.paragraph_after_pt)
        s.paragraph_format.widow_control = True

    if theme.table_paragraph_after_pt is not None:
        if (
            s := _style_to_configure(
                styles, "MD Table Text", resolve_style_name(document, config, "MD Normal"), preserve
            )
        ) is not None:
            s.paragraph_format.space_after = Pt(theme.table_paragraph_after_pt)

    for level in range(1, 7):
        base_name = f"Heading {level}" if f"Heading {level}" in styles else "MD Normal"
        if (
            s := _style_to_configure(styles, f"MD Heading {level}", base_name, preserve)
        ) is not None:
            _set_font(s, heading_font, east_asia, complex_script)
            s.font.size = Pt(theme.heading_sizes_pt[level - 1])
            s.font.color.rgb = RGBColor.from_string(theme.heading_color)
            s.paragraph_format.keep_with_next = True
            s.paragraph_format.keep_together = True
            if theme.heading_space_before_pt is not None:
                s.paragraph_format.space_before = Pt(theme.heading_space_before_pt)
            if theme.heading_space_after_pt is not None:
                s.paragraph_format.space_after = Pt(theme.heading_space_after_pt)
            if level == 1:
                s.paragraph_format.page_break_before = config.h1_page_break_before
            _outline(s, level - 1)

    if (
        s := _style_to_configure(
            styles, "MD Quote", "Quote" if "Quote" in styles else "MD Normal", preserve
        )
    ) is not None:
        _set_font(s, body_font, east_asia, complex_script)
        s.paragraph_format.left_indent = Pt(theme.quote_indent_pt)
        s.paragraph_format.keep_together = True

    if (s := _style_to_configure(styles, "MD Code", "MD Normal", preserve)) is not None:
        _set_font(s, code_font, code_font, code_font)
        s.font.size = Pt(theme.code_size_pt)
        s.paragraph_format.keep_together = True
        s.paragraph_format.space_before = Pt(4)
        s.paragraph_format.space_after = Pt(4)

    if (s := _style_to_configure(styles, "MD Equation", "MD Normal", preserve)) is not None:
        s.paragraph_format.keep_together = True
    if (s := _style_to_configure(styles, "MD Caption", "MD Normal", preserve)) is not None:
        _set_font(s, body_font, east_asia, complex_script)
        s.font.size = Pt(max(8.5, theme.body_size_pt - 1.0))
        s.font.italic = True
        s.font.color.rgb = RGBColor.from_string("000000")

    if (s := _style_to_configure(styles, "Footnote Text", "MD Normal", preserve)) is not None:
        _set_font(s, body_font, east_asia, complex_script)
        s.font.size = Pt(max(8.0, theme.body_size_pt - 2.0))
        s.paragraph_format.space_after = Pt(0)
    if (
        s := _style_to_configure(
            styles, "Footnote Reference", None, preserve, kind=WD_STYLE_TYPE.CHARACTER
        )
    ) is not None:
        _set_font(s, body_font, east_asia, complex_script)
        rpr = s.element.get_or_add_rPr()
        get_or_add(rpr, "w:vertAlign").set(qn("w:val"), "superscript")

    ensure_professional_styles(document, config)


def validate_style_mapping(document, config: RenderConfig, reporter: DiagnosticReporter) -> None:
    """Validate template style targets before content emission begins."""
    for canonical, target in config.style_map.mapping.items():
        source_file = str(Path(config.template).expanduser().resolve()) if config.template else None
        if target in document.styles:
            _require_style_type(
                document.styles[target],
                WD_STYLE_TYPE.PARAGRAPH,
                canonical=canonical,
                source_file=source_file,
            )
            continue
        message = f"Mapped template style '{target}' for '{canonical}' was not found."
        if config.style_map.missing == "error":
            diagnostic = Diagnostic(
                "error",
                "TEMPLATE401",
                message,
                source_file,
                remediation="Add the mapped style to the template or remove/correct the style mapping.",
            )
        else:
            diagnostic = Diagnostic(
                "warning",
                "TEMPLATE201",
                message,
                source_file,
                remediation="Add the mapped style to the template or remove/correct the style mapping.",
            )
        if diagnostic.severity == "error":
            raise MddocxError(diagnostic)
        reporter.diagnostics.append(diagnostic)


def resolve_style_name(document, config: RenderConfig, canonical: str) -> str:
    target = config.style_map.mapping.get(canonical)
    return target if target and target in document.styles else canonical


def _mapped_heading_style(
    document, config: RenderConfig, canonical: str, cache: dict[tuple[str, str], str]
) -> str:
    target_name = resolve_style_name(document, config, canonical)
    if canonical not in config.style_map.mapping:
        return target_name
    level = _HEADING_LEVELS.get(canonical)
    if level is None:
        return target_name
    target = document.styles[target_name]
    native = builtin_heading_level(target.name)
    if target.type != WD_STYLE_TYPE.PARAGRAPH or native is None or native == level:
        return target_name
    key = (canonical, target.style_id)
    if key in cache:
        return cache[key]
    # Word fixes built-in heading levels; a derived style retains the mapped appearance.
    names = {(style.name or "").casefold() for style in document.styles}
    identifiers = {(style.style_id or "").casefold() for style in document.styles}
    base = f"MD Heading {level + 1} from {target.name}"
    name, suffix = base, 2
    while name.casefold() in names:
        name, suffix = f"{base} ({suffix})", suffix + 1
    style = document.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    ident, suffix = style.style_id, 2
    while style.style_id.casefold() in identifiers:
        style.style_id, suffix = f"{ident}_{suffix}", suffix + 1
    style.base_style = target
    _outline(style, level)
    cache[key] = name
    return name


def _set_paragraph_shading(style, fill: str) -> None:
    shd = get_or_add(style.element.get_or_add_pPr(), "w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), fill)


def ensure_professional_styles(document, config: RenderConfig) -> None:
    styles = document.styles
    theme = get_theme(config.theme)
    fonts = FontSlots.resolve(config, theme)
    body_font = fonts.body
    heading_font = fonts.headings
    east_asia = fonts.east_asia
    complex_script = fonts.complex_script
    preserve = bool(config.template and config.preserve_template_styles)

    if (s := _style_to_configure(styles, "MD Title", "MD Normal", preserve)) is not None:
        _set_font(s, heading_font, east_asia, complex_script)
        s.font.size = Pt(28)
        s.font.bold = True
        s.font.color.rgb = RGBColor(0, 0, 0)
        s.paragraph_format.space_after = Pt(12)
    if (s := _style_to_configure(styles, "MD Subtitle", "MD Normal", preserve)) is not None:
        _set_font(s, body_font, east_asia, complex_script)
        s.font.size = Pt(16)
        s.font.color.rgb = RGBColor(0, 0, 0)
        s.paragraph_format.space_after = Pt(10)
    if (s := _style_to_configure(styles, "MD Abstract", "MD Normal", preserve)) is not None:
        _set_font(s, body_font, east_asia, complex_script)
        s.paragraph_format.left_indent = Pt(18)
        s.paragraph_format.right_indent = Pt(18)
        s.paragraph_format.keep_together = True
    if (s := _style_to_configure(styles, "MD Code Label", "MD Normal", preserve)) is not None:
        _set_font(s, fonts.code, None, None)
        s.font.size = Pt(max(8.0, theme.code_size_pt - 0.5))
        s.font.bold = True
        s.paragraph_format.space_after = Pt(0)
        s.paragraph_format.keep_with_next = True
    callout_fills = {
        "Note": "F2F2F2",
        "Tip": "EEF7EE",
        "Important": "EEF3FA",
        "Warning": "FFF4E5",
        "Caution": "FDECEC",
        "Example": "F5F0FA",
    }
    for kind, fill in callout_fills.items():
        name = f"MD Callout {kind}"
        s = _style_to_configure(styles, name, "MD Normal", preserve)
        if s is None:
            continue
        _set_font(s, body_font, east_asia, complex_script)
        s.paragraph_format.left_indent = Pt(12)
        s.paragraph_format.right_indent = Pt(6)
        s.paragraph_format.space_before = Pt(4)
        s.paragraph_format.space_after = Pt(4)
        s.paragraph_format.keep_together = True
        _set_paragraph_shading(s, fill)
