"""Compare normalized Markdown and a DOCX package without rendering either."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass, field as dataclass_field, replace
from difflib import SequenceMatcher
from itertools import zip_longest
from io import BytesIO
from hashlib import sha256
import json
from pathlib import PurePosixPath
import posixpath
import re
from typing import Literal
from zipfile import ZipFile

from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml.ns import qn
from docx.shared import Mm
from lxml import etree

from .ast import block, inline
from .ast.base import Document, Node, SourcePosition
from .bibliography import prepare_bibliography
from .chart_data import prepare_chart_entry
from .chart_verification import chart_data_issue, workbook_data_issue
from .config import RenderConfig
from .data import load_data_table
from .diagnostics import Diagnostic, DiagnosticReporter
from .diagrams import MermaidRenderer, MermaidRenderError
from .inspection import M, NS, R, W
from .layout import LayoutPlanner, allocate_table_widths_mm
from .layout_table import (
    FORM_PHOTO_LABEL,
    parse_layout_table,
    parse_ruled_rows,
    parse_text_form,
    text_layout_kind,
)
from .math.latex import UnsupportedLatexError
from .math.normalize import normalize_equation
from .math.validation import (
    explicit_nary_limits_preserved,
    source_matrices_preserved,
    source_phantoms_preserved,
    source_tokens_preserved,
    validate_omml,
    visible_omml,
)
from .ooxml.bangla import LEGACY_BANGLA_FONT, decode_bijoy
from .ooxml.charts import C, CHART_REL, PACKAGE_REL
from .ooxml.fields import (
    _FIELD_TOKEN_RE,
    WordField,
    read_field_content,
    read_field_instructions,
    read_story_fields,
)
from .ooxml.text import INLINE_MATH_SEPARATOR, clean_xml_text
from .ooxml.package import document_part_path, note_part_path, relationship_target
from .ooxml.style_reader import ParagraphStyleReader
from .references import ReferenceRegistry
from .table_grid import iter_grid_rows, repeatable_header_rows, table_grid
from .template_verification import (
    TemplateSnapshot,
    story_override,
)

BODY = "word/document.xml"
_TEX_COMMAND = re.compile(r"\\([A-Za-z]+|.)")
_NATIVE_MATH = {
    "frac": "f",
    "dfrac": "f",
    "tfrac": "f",
    "genfrac": "f",
    "binom": "f",
    "dbinom": "f",
    "tbinom": "f",
    "sqrt": "rad",
}


def _sequence_fields(label: str, number, section_scoped: bool) -> tuple[tuple[str, ...], ...]:
    sequence = ("SEQ", label, r"\*", "ARABIC")
    if section_scoped and isinstance(number, str) and "." in number:
        reset = (r"\r", "1") if number.split(".", 1)[1] == "1" else ()
        return (("SEQ", "Section", r"\c"), sequence + reset + (r"\s", "1"))
    return (sequence,)


@dataclass(frozen=True, slots=True)
class VerificationFinding:
    code: str
    message: str
    part: str = BODY
    source_file: str | None = None
    line: int | None = None


@dataclass(frozen=True, slots=True)
class VerificationResult:
    checked_units: int
    findings: tuple[VerificationFinding, ...]
    diagnostics: tuple[Diagnostic, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.findings

    def to_json(self) -> str:
        return json.dumps({**asdict(self), "ok": self.ok}, ensure_ascii=True, indent=2)


@dataclass(frozen=True, slots=True)
class _Unit:
    kind: str
    content: tuple
    source: Node | None = None
    element: etree._Element | None = dataclass_field(default=None, compare=False, repr=False)
    numbering: tuple | None = None

    @property
    def key(self) -> tuple:
        return (
            (self.kind, self.content, self.numbering)
            if self.kind == "list"
            else (self.kind, self.content)
        )


@dataclass(frozen=True, slots=True)
class _SectionStart:
    offset: int
    orientation: Literal["portrait", "landscape"]
    source: Node | None = None
    restoration: bool = False
    break_type: str = "nextPage"
    page: tuple[int, ...] | None = None


def compare_document(
    document: Document,
    roots: dict[str, etree._Element],
    config: RenderConfig,
    package: bytes,
    *,
    template: TemplateSnapshot | None = None,
) -> VerificationResult:
    expected: list[_Unit] = []
    findings: list[VerificationFinding] = []
    caption_counts: dict[str, int] = {}
    caption_section = 0
    section_initialized = False
    sections = [_SectionStart(0, config.page.orientation)]
    preserve_page = bool(config.template is not None and config.preserve_template_page_setup)
    template_units = []
    if template is not None:
        template_styles = ParagraphStyleReader(template.roots)
        template_units, template_ends, template_coverage, _ = _read_body(
            template.roots, template_styles, style_roles=template.style_roles
        )
        template_source = Node(source=SourcePosition(file=template.source_file))
        template_units = [replace(unit, source=template_source) for unit in template_units]
        expected.extend(template_units)
        sections = [
            _SectionStart(
                template_ends[index - 1][0] if index else 0,
                "landscape" if page[0] > page[1] else "portrait",
                break_type=template_ends[index][2],
                page=page,
            )
            for index, page in enumerate(template.pages)
        ] or sections
        if not template.explicit_final_section:
            findings.append(
                _finding(
                    "VERIFY304",
                    "Implicit final template section properties have incomplete verification coverage.",
                )
            )
        findings.extend(
            _finding("VERIFY304", reason, part=part)
            for part, reason in sorted(template_styles.issues)
        )
        findings.extend(_finding("VERIFY304", reason) for reason in template_coverage)
        if template.ambiguous_roles:
            findings.append(
                _finding(
                    "VERIFY304",
                    "Template styles share ambiguous paragraph roles: "
                    + ", ".join(template.ambiguous_roles)
                    + ".",
                )
            )
    layout = LayoutPlanner(config)
    references = ReferenceRegistry.from_document(
        document,
        _plain_text,
        config.references.equation_number_format,
        config.references.caption_number_format,
        config.references.listing_numbering,
        image_captions_from_title=config.image_captions_from_title,
        mermaid_enabled=config.mermaid.enabled,
        reserved_bookmarks=template.reserved_bookmarks(config) if template else (),
    )
    bibliography, citation_style, cited_keys, citation_bookmarks, has_bibliography = (
        prepare_bibliography(document, config, references)
    )
    bibliography_diagnostics = tuple(
        Diagnostic("warning", *diagnostic.split(" ", 1)) for diagnostic in bibliography.diagnostics
    )
    bibliography_rendered = False
    expected_bibliography: set[str] = set()
    notes: dict[str, int] = {}
    note_kind = config.notes.style
    actual_note_part = note_part_path(roots, note_kind)
    note_part = actual_note_part or f"word/{note_kind}s.xml"
    template_notes = _template_notes(template.roots) if template is not None else {}
    first_note = 1 + max(
        (int(ident) for ident in template_notes.get(note_kind, {}) if ident.isdigit()), default=0
    )
    expected_math: list[tuple[str, Node]] = []
    expected_charts: list[block.ChartBlock] = []
    expected_panels: list[tuple[_Unit, tuple[int, int], str, bool]] = []

    def incomplete(reason: str, node: Node | None = None) -> None:
        findings.append(_finding("VERIFY304", reason, node))

    if any(item.code in {"CITE205", "CITE206"} for item in bibliography_diagnostics):
        incomplete("The requested CSL style is unavailable; fallback citation formatting was used.")

    def start_section(
        orientation: Literal["portrait", "landscape"], node: Node, *, automatic: bool = False
    ) -> None:
        prior = sections[-1]
        page = prior.page
        if page is not None:
            width, height, *margins = page
            if (width > height) != (orientation == "landscape"):
                width, height = height, width
            page = (width, height, *margins)
        start = _SectionStart(len(expected), orientation, node, page=page)
        if prior.offset == start.offset and (
            prior.restoration
            or (
                automatic
                and len(sections) == 1
                and not template_units
                and (template is None or len(template.roots[BODY].find(qn("w:body"))) == 1)
            )
        ):
            sections[-1] = start
        else:
            sections.append(start)

    def expected_inlines(nodes, *, in_note: bool = False) -> tuple:
        tokens = []
        for node in nodes:
            if isinstance(node, inline.Text):
                tokens.append(clean_xml_text(node.text))
            elif isinstance(node, inline.InlineCode):
                tokens.append(clean_xml_text(node.code))
            elif isinstance(node, (inline.Strong, inline.Emphasis, inline.Strikethrough)):
                tokens.extend(expected_inlines(node.children, in_note=in_note))
            elif isinstance(node, inline.SoftBreak):
                tokens.append(" ")
            elif isinstance(node, inline.HardBreak):
                tokens.append(("break",))
            elif isinstance(node, inline.InlineMath):
                tokens.append(("math",))
                expected_math.append((node.source_text, node))
            elif isinstance(node, inline.Comment):
                if config.native_comments.enabled and not in_note:
                    tokens.append("\u200b")
                incomplete("Inline Comment coverage is incomplete.", node)
            elif isinstance(node, inline.Image):
                tokens.append(("image", clean_xml_text(node.alt)))
            elif isinstance(node, inline.Link):
                href = node.href
                content = expected_inlines(node.children, in_note=in_note)
                if href.startswith("#"):
                    target = references.get(href[1:])
                    if target is None:
                        incomplete("Unresolved internal hyperlink.", node)
                        tokens.extend(content)
                        continue
                    href = "#" + target.bookmark
                tokens.append(("link", href, content))
            elif isinstance(node, inline.FootnoteReference):
                if node.label in document.footnotes and not in_note:
                    number = notes.setdefault(node.label, len(notes) + first_note)
                    tokens.append(("note", note_kind, str(number)))
                else:
                    tokens.append(f"[^{node.label}]")
            elif isinstance(node, inline.Citation):
                missing = [key for key in node.keys if key not in bibliography.entries]
                if missing:
                    incomplete("Unresolved citation keys: " + ", ".join(missing) + ".", node)
                text = clean_xml_text(bibliography.cite(node.keys, citation_style, node.suffix))
                if (
                    config.citations.hyperlink_citations
                    and has_bibliography
                    and len(node.keys) == 1
                    and not missing
                ):
                    tokens.append(("link", "#" + citation_bookmarks[node.keys[0]], (text,)))
                else:
                    tokens.append(text)
            elif isinstance(node, inline.CrossReference) and config.references.enabled:
                target = references.get(node.target)
                if not target:
                    tokens.append((node.prefix + " " if node.prefix else "") + "@" + node.target)
                    continue
                prefix = node.prefix
                if (
                    prefix is None
                    and config.references.include_prefix_in_crossrefs
                    and target.kind != "Section"
                ):
                    prefix = getattr(config.references, f"{target.kind.lower()}_label", target.kind)
                if prefix and not (
                    target.kind == "Section"
                    and (target.title or "").lower().startswith(prefix.lower())
                ):
                    tokens.append(prefix + " ")
                value = (
                    str(target.number) if target.number is not None else target.title or node.target
                )
                tokens.append(
                    ("ref", target.bookmark, r"\h", _merge_text((clean_xml_text(value),)))
                )
            else:
                incomplete(f"Inline {type(node).__name__} coverage is incomplete.", node)
        return _merge_text(tokens)

    def captioned(units: list[_Unit], label: str, text: str | None, node) -> None:
        if text is None:
            expected.extend(units)
            return
        target = references.get(node.identifier) if node.identifier else None
        fields: tuple[tuple[str, ...], ...] = ()
        initial_counter: tuple[_Unit, ...] = ()
        visible = clean_xml_text(text)
        if label != "Listing" or config.references.listing_numbering:
            count = caption_counts.get(label, 0) + 1
            caption_counts[label] = count
            number: int | str = count
            if config.references.caption_number_format == "section":
                initial_counter = initialize_section_counter(node)
                number = f"{max(1, caption_section)}.{count}"
            fields = _sequence_fields(
                label,
                number,
                config.references.caption_number_format == "section",
            )
            display = getattr(config.references, f"{label.lower()}_label")
            visible = display + " " + str(number) + (" — " + visible if text else "")
        caption = _Unit(
            "caption",
            (_merge_text((visible,)), target.bookmark if target else None, fields),
            node,
        )
        if getattr(config.references, f"{label.lower()}_caption_position") == "above":
            expected.extend((*initial_counter, caption, *units))
        else:
            expected.extend((*units, *initial_counter, caption))

    def initialize_section_counter(node: Node) -> tuple[_Unit, ...]:
        nonlocal section_initialized
        if section_initialized:
            return ()
        section_initialized = True
        return (_Unit("section counters", (("SEQ", "Section", r"\r", "1"),), node),)

    def bibliography_units(node: Node | None = None) -> None:
        nonlocal bibliography_rendered
        if bibliography_rendered:
            return
        bibliography_rendered = True
        title = clean_xml_text(config.citations.bibliography_title)
        last = expected[-1] if expected else None
        if not (
            last
            and last.kind == "heading"
            and all(isinstance(token, str) for token in last.content[2])
            and "".join(last.content[2]).strip().casefold() == title.strip().casefold()
        ):
            expected.append(_Unit("heading", (1, None, _merge_text((title,))), node))
        keys = (
            None if config.citations.bibliography_include == "all" or not cited_keys else cited_keys
        )
        for key, segments in bibliography.formatted_segments(citation_style, keys):
            tokens = []
            for segment in segments:
                text = clean_xml_text(segment.text)
                tokens.append(
                    ("link", segment.href, (text,))
                    if segment.href and config.citations.hyperlink_doi_and_url
                    else text
                )
            bookmark = citation_bookmarks[key]
            expected_bibliography.add(bookmark)
            expected.append(_Unit("bibliography entry", (bookmark, _merge_text(tokens)), node))

    def blocks(nodes, level: int = 0) -> None:
        nonlocal caption_section, section_initialized
        for node in nodes:
            if isinstance(node, block.Heading):
                if node.level == 1:
                    caption_section += 1
                    if config.references.caption_number_format == "section":
                        caption_counts.clear()
                target = references.get(node.identifier) if node.identifier else None
                bookmark = target.bookmark if config.heading_bookmarks and target else None
                expected.append(
                    _Unit("heading", (node.level, bookmark, expected_inlines(node.children)), node)
                )
                if node.level == 1:
                    resets = []
                    if (
                        config.references.enabled
                        and config.references.equation_number_format == "section"
                    ):
                        resets.append("Equation")
                    if config.references.caption_number_format == "section":
                        resets.extend(("Figure", "Table", "Listing"))
                    if resets:
                        section_initialized = True
                        section_field = (
                            ("SEQ", "Section", r"\r", "1")
                            if caption_section == 1
                            else ("SEQ", "Section", r"\*", "ARABIC")
                        )
                        reset_fields = (section_field,) + tuple(
                            ("SEQ", label, r"\r", "0") for label in resets
                        )
                        expected.append(_Unit("section counters", reset_fields, node))
            elif isinstance(node, block.Paragraph):
                expected.append(_Unit("paragraph", expected_inlines(node.children), node))
            elif isinstance(node, (block.BulletList, block.OrderedList)):
                list_format = "bullet" if isinstance(node, block.BulletList) else "decimal"
                list_number = getattr(node, "start", 1)
                for item in node.items:
                    numbered = False
                    kind = "task" if item.task_checked is not None else "list"
                    marker = item.task_checked if kind == "task" else level
                    numbering = (
                        (list_format, list_number if list_format == "decimal" else None, True)
                        if kind == "list"
                        else None
                    )
                    if not item.children or not isinstance(item.children[0], block.Paragraph):
                        expected.append(_Unit(kind, (marker, ()), item, numbering=numbering))
                        numbered = True
                    for child in item.children:
                        if isinstance(child, block.Paragraph) and not numbered:
                            expected.append(
                                _Unit(
                                    kind,
                                    (marker, expected_inlines(child.children)),
                                    child,
                                    numbering=numbering,
                                )
                            )
                            numbered = True
                        else:
                            blocks([child], level + 1)
                    if kind == "list":
                        list_number += 1
            elif isinstance(node, block.BlockQuote):
                blocks(node.children, level)
            elif isinstance(node, block.Callout):
                first = True
                kind = (node.kind or "note").lower()
                title = clean_xml_text(node.title or config.callouts.labels.get(kind, kind.title()))
                for child in node.children or [block.Paragraph()]:
                    if isinstance(child, block.Paragraph):
                        prefix = (title + (" — " if child.children else ""),) if first else ()
                        expected.append(
                            _Unit(
                                "paragraph",
                                _merge_text((*prefix, *expected_inlines(child.children))),
                                child,
                            )
                        )
                        first = False
                    else:
                        if first:
                            expected.append(_Unit("paragraph", (title,), node))
                            first = False
                        blocks([child], level)
            elif isinstance(node, block.DefinitionList):
                for item in node.items:
                    expected.append(_Unit("paragraph", expected_inlines(item.term), item))
                    expected.append(_Unit("paragraph", expected_inlines(item.definition), item))
            elif isinstance(node, block.HorizontalRule):
                expected.append(_Unit("paragraph", (), node))
            elif isinstance(node, block.SectionBreak):
                orientation = node.orientation or (
                    sections[-1].orientation if preserve_page else config.page.orientation
                )
                start_section(orientation, node)
            elif isinstance(node, block.DataTableBlock):
                blocks([load_data_table(node, config)], level)
            elif isinstance(node, block.Table):
                columns, placements = table_grid(node, config.limits.max_table_cells)
                if preserve_page:
                    page = sections[-1].page
                    available = (page[0] - page[4] - page[5]) * 25.4 / 1440
                    rotate = bool(
                        config.table.auto_landscape
                        and columns
                        and sections[-1].orientation == "portrait"
                        and (
                            columns >= config.table.landscape_min_columns
                            or allocate_table_widths_mm(node, config, available).intrinsic_total_mm
                            > available * config.table.landscape_width_ratio
                        )
                    )
                else:
                    rotate = (
                        sections[-1].orientation == "portrait"
                        and layout.landscape_reason(node, columns) is not None
                    )
                if rotate:
                    start_section("landscape", node, automatic=True)
                repeat = repeatable_header_rows(node) if config.table.repeat_header else 0
                expected_rows = tuple(
                    (
                        index < repeat,
                        tuple(
                            (
                                entry.span,
                                entry.merge,
                                expected_inlines(entry.cell.children) if entry.cell else (),
                            )
                            for entry in cells
                        ),
                    )
                    for index, cells in enumerate(iter_grid_rows(columns, placements))
                )
                title = (
                    (node.caption or ("Table" if node.identifier else None))
                    if config.references.captions
                    else None
                )
                captioned(
                    [_Unit("table", (columns, expected_rows), node)] if columns else [],
                    "Table",
                    title,
                    node,
                )
                if rotate and config.table.restore_portrait_after_landscape:
                    page = sections[-1].page
                    if page is not None:
                        page = (page[1], page[0], *page[2:])
                    sections.append(
                        _SectionStart(len(expected), "portrait", node, restoration=True, page=page)
                    )
            elif isinstance(node, block.ImageBlock):
                title = (
                    (
                        node.caption
                        or (node.title if config.image_captions_from_title else None)
                        or (node.alt if node.identifier else None)
                    )
                    if config.references.captions
                    else None
                )
                decorative = node.decorative and config.accessibility.mark_decorative_images
                token = ("image", "") if decorative else ("image", clean_xml_text(node.alt))
                captioned([_Unit("paragraph", (token,), node)], "Figure", title, node)
            elif isinstance(node, block.ChartBlock) and config.charts.enabled:
                expected_charts.append(node)
                title = (
                    (node.caption or node.title or ("Chart" if node.identifier else None))
                    if config.references.captions
                    else None
                )
                captioned([_Unit("paragraph", (("chart",),), node)], "Figure", title, node)
            elif isinstance(node, block.MathBlock):
                expected_math.append((node.source_text, node))
                if (
                    node.identifier
                    and config.references.enabled
                    and config.references.equation_numbering
                ):
                    target = references.get(node.identifier)
                    if config.references.equation_number_format == "section":
                        expected.extend(initialize_section_counter(node))
                    fields = _sequence_fields(
                        "Equation",
                        target.number if target else None,
                        config.references.equation_number_format == "section",
                    )
                    expected.append(
                        _Unit(
                            "numbered equation", (target.bookmark if target else None, fields), node
                        )
                    )
                else:
                    expected.append(_Unit("paragraph", (("math",),), node))
                if node.caption:
                    text = _merge_text((clean_xml_text(node.caption),))
                    expected.append(_Unit("caption", (text, None, ()), node))
            elif isinstance(node, block.CodeBlock):
                title = (
                    (node.caption or ("Code listing" if node.identifier else None))
                    if config.references.captions
                    else None
                )
                layout_units = _expected_text_layout(node, config.limits.max_table_cells)
                if layout_units is not None:
                    captioned(layout_units, "Listing", title, node)
                    continue
                language = (node.language or "text").strip() or "text"
                if language.lower() == "mermaid" and config.mermaid.enabled:
                    page = sections[-1].page
                    if page is None:
                        width, height = (210, 297) if config.page.size == "A4" else (215.9, 279.4)
                        if sections[-1].orientation == "landscape":
                            width, height = height, width
                        page = (
                            Mm(width).twips,
                            Mm(height).twips,
                            *(
                                Mm(getattr(config.page.margins, side)).twips
                                for side in ("top", "bottom", "left", "right")
                            ),
                        )
                    diagram = MermaidRenderer(
                        max_source_chars=config.mermaid.max_source_chars,
                        max_nodes=config.mermaid.max_nodes,
                        max_edges=config.mermaid.max_edges,
                    )
                    try:
                        plan = diagram.plan_pages(
                            node.code,
                            width_inches=(page[0] - page[4] - page[5]) / 1440,
                            height_inches=(page[1] - page[2] - page[3]) / 1440,
                        )
                    except MermaidRenderError:
                        incomplete(
                            "Unsupported Mermaid source is checked only as editable code.", node
                        )
                        title = None
                    else:
                        if plan is None:
                            incomplete("Non-flowchart Mermaid coverage is incomplete.", node)
                            continue
                        units = []
                        for index in range(len(plan.panels)):
                            description = plan.description(index)
                            prefix = (
                                (
                                    f"Flowchart continued ({index + 1} of {len(plan.panels)})",
                                    ("break",),
                                )
                                if index
                                else ()
                            )
                            unit = _Unit(
                                "paragraph", (*prefix, ("image", clean_xml_text(description))), node
                            )
                            units.append(unit)
                            expected_panels.append(
                                (unit, plan.panel_size(index), plan.binding(index), index > 0)
                            )
                        for heading, items in (
                            ("Flowchart nodes", plan.node_key),
                            (
                                "Flowchart conditions",
                                [f"{i}. {text}" for i, text in enumerate(plan.legend, 1)],
                            ),
                        ):
                            if items:
                                units.append(_Unit("paragraph", (heading,), node))
                                units.extend(
                                    _Unit("paragraph", (clean_xml_text(text),), node)
                                    for text in items
                                )
                        diagram_title = (
                            (node.caption or ("Diagram" if node.identifier else None))
                            if config.references.captions
                            else None
                        )
                        captioned(units, "Figure", diagram_title, node)
                        continue
                lines = node.code.splitlines() or [""]
                numbers = (
                    config.code.line_numbers if node.line_numbers is None else node.line_numbers
                )
                label = (
                    config.code.show_language_label
                    if node.show_language_label is None
                    else node.show_language_label
                )
                units = []
                if label and language.lower() not in {"text", "plain", "plaintext"}:
                    units.append(_Unit("paragraph", (clean_xml_text(language),), node))
                for index, line in enumerate(lines, 1):
                    line_number = f"{index:>{len(str(len(lines)))}}  " if numbers else ""
                    units.append(
                        _Unit("paragraph", _merge_text((line_number + clean_xml_text(line),)), node)
                    )
                captioned(units, "Listing", title, node)
            elif isinstance(node, block.PageBreak):
                expected.append(_Unit("paragraph", (("page-break",),), node))
            elif isinstance(node, block.BibliographyBlock):
                bibliography_units(node)
            else:
                incomplete(f"Block {type(node).__name__} coverage is incomplete.", node)

    expected.extend(_expected_front_matter(config))
    blocks(document.children)
    if config.citations.auto_bibliography and cited_keys:
        bibliography_units()
    if sections[-1].restoration and sections[-1].offset == len(expected):
        sections.pop()
    if config.extensions or config.plugins.names:
        incomplete("Extensions have limited verification coverage.")
    body_math = expected_math
    expected_notes: dict[str, tuple] = {}
    note_math: dict[str, list[tuple[str, Node]]] = {}
    note_sources: dict[str, Node] = {}
    for label, number in list(notes.items()):
        ident = str(number)
        expected_math = []
        content = document.footnotes[label]
        if content:
            note_sources[ident] = content[0]
        expected_notes[ident] = expected_inlines(content, in_note=True)
        note_math[ident] = expected_math
    actual_notes = {}
    for kind in ("footnote", "endnote"):
        entries = template_notes.get(kind, {})
        if kind == note_kind:
            expected_notes.update(entries)
        else:
            actual_entries = _template_notes(roots).get(kind, {})
            if entries != actual_entries:
                findings.append(
                    _finding(
                        "VERIFY303",
                        "Changed or missing retained template notes.",
                        part=note_part_path(roots, kind) or "word/_rels/document.xml.rels",
                    )
                )
    if actual_note_part in roots:
        note_links = _hyperlink_targets(roots, note_part)
        for item in roots[note_part]:
            ident = item.get(f"{{{W}}}id")
            if item.tag == f"{{{W}}}{note_kind}" and ident and not item.get(f"{{{W}}}type"):
                tokens = _read_inlines(item, note_links)
                if tokens and isinstance(tokens[0], str):
                    tokens = _merge_text((tokens[0].removeprefix(" "), *tokens[1:]))
                actual_notes[ident] = tokens
                if ident in note_math:
                    findings.extend(_equation_findings(note_math[ident], item, note_part))
    for ident in sorted(set(expected_notes) | set(actual_notes)):
        if expected_notes.get(ident) != actual_notes.get(ident):
            findings.append(
                _finding(
                    "VERIFY303",
                    f"Changed or missing {note_kind} {ident}.",
                    note_sources.get(ident),
                    part=note_part,
                )
            )
    main = roots[BODY].find("w:body", NS)
    styles = ParagraphStyleReader(roots)
    actual, section_ends, field_coverage, toc_content = _read_body(
        roots, styles, expected_bibliography, style_roles=template.style_roles if template else None
    )
    findings.extend(_flowchart_findings(expected_panels, expected, actual, roots, package))
    retained = {
        unit.element
        for wanted, unit in zip(template_units, actual)
        if wanted.key == unit.key and unit.element is not None
    }
    if main is not None:
        findings.extend(_equation_findings(body_math, main, BODY, excluded=toc_content | retained))
    for reason in field_coverage:
        incomplete(reason)
    findings.extend(
        _finding("VERIFY304", reason, part=part) for part, reason in sorted(styles.issues)
    )
    template_charts = sum(1 for _ in template.roots[BODY].iter(f"{{{C}}}chart")) if template else 0
    findings.extend(_chart_findings(roots, expected_charts, config, package, skip=template_charts))
    if template is not None:
        findings.extend(
            _template_findings(template, template_units, actual, roots, config, package, sections)
        )
    for part in (BODY, note_part):
        if part in roots:
            linked = set()
            if template is not None:
                if part == BODY and all(
                    wanted.key == found.key for wanted, found in zip(template_units, actual)
                ):
                    linked.update(
                        _retained_linked_pictures(
                            [unit.element for unit in template_units if unit.element is not None],
                            [
                                unit.element
                                for unit in actual[: len(template_units)]
                                if unit.element is not None
                            ],
                        )
                    )
                elif part == note_part:
                    before_part = note_part_path(template.roots, note_kind)
                    if before_part in template.roots:
                        wanted = {
                            node.get(qn("w:id")): node for node in template.roots[before_part]
                        }
                        for found in roots[part]:
                            before = wanted.get(found.get(qn("w:id")))
                            if before is not None:
                                linked.update(_retained_linked_pictures([before], [found]))
            findings.extend(_image_findings(roots, part, expected_links=linked))
    expected_keys = [unit.key for unit in expected]
    actual_keys = [unit.key for unit in actual]
    if expected_keys == actual_keys:
        if not any(finding.code == "VERIFY304" for finding in findings):
            changed = _section_finding(sections, section_ends, len(expected))
            if changed is not None:
                findings.append(changed)
        return VerificationResult(len(expected), tuple(findings), bibliography_diagnostics)
    if max(len(expected), len(actual)) > 4000:
        # shortcut: diagnose the first difference for very long files, until a bounded diff is needed.
        first = next(
            (i for i, pair in enumerate(zip(expected_keys, actual_keys)) if pair[0] != pair[1]),
            min(len(expected), len(actual)),
        )
        wanted, found = expected[first : first + 1], actual[first : first + 1]
        findings.append(
            _finding(
                "VERIFY303",
                f"Unit {first + 1}. {_replacement_message(wanted, found)}",
                wanted[0].source if wanted else None,
                part=_changed_part(wanted, found, roots),
            )
        )
        return VerificationResult(len(expected), tuple(findings), bibliography_diagnostics)
    matcher = SequenceMatcher(None, expected_keys, actual_keys, autojunk=False)
    for operation, start, end, actual_start, actual_end in matcher.get_opcodes():
        if operation == "equal":
            continue
        if operation == "insert":
            findings.append(
                _finding("VERIFY302", f"Unexpected {_describe(actual[actual_start:actual_end])}.")
            )
        elif operation == "delete":
            findings.append(
                _finding(
                    "VERIFY301",
                    f"Missing {_describe(expected[start:end])}.",
                    expected[start].source,
                )
            )
        else:
            findings.append(
                _finding(
                    "VERIFY303",
                    _replacement_message(expected[start:end], actual[actual_start:actual_end]),
                    expected[start].source,
                    part=_changed_part(expected[start:end], actual[actual_start:actual_end], roots),
                )
            )
    return VerificationResult(len(expected), tuple(findings), bibliography_diagnostics)


def _flowchart_findings(panels, expected, actual, roots, package):
    if not panels:
        return []
    from PIL import Image
    import warnings

    findings = []
    positions = {id(unit): index for index, unit in enumerate(expected)}
    with ZipFile(BytesIO(package)) as archive:
        for unit, size, expected_binding, continued in panels:
            index = positions[id(unit)]
            if index >= len(actual) or unit.key != actual[index].key:
                continue
            paragraph = actual[index].element
            page_break = paragraph.find("w:pPr/w:pageBreakBefore", NS)
            enabled = page_break is not None and page_break.get(qn("w:val"), "1").lower() not in {
                "0",
                "false",
                "off",
            }
            if enabled != continued:
                findings.append(
                    _finding("VERIFY303", "Changed flowchart panel page break.", unit.source)
                )
            pictures = list(paragraph.iter(qn("pic:pic")))
            if len(pictures) != 1:
                findings.append(
                    _finding("VERIFY303", "Changed flowchart panel picture count.", unit.source)
                )
                continue
            blip = pictures[0].find(f"./{qn('pic:blipFill')}/{qn('a:blip')}")
            target = (
                relationship_target(roots, BODY, blip.get(qn("r:embed")))
                if blip is not None
                else ""
            )
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("error", Image.DecompressionBombWarning)
                    with Image.open(BytesIO(archive.read(target))) as picture:
                        found_size = picture.size
                        binding = picture.info.get("mddocx.flowchart")
                        picture.verify()
            except (
                KeyError,
                OSError,
                ValueError,
                SyntaxError,
                Image.DecompressionBombError,
                Image.DecompressionBombWarning,
            ):
                findings.append(
                    _finding(
                        "VERIFY303",
                        "Unreadable flowchart panel image.",
                        unit.source,
                        part=target or BODY,
                    )
                )
                continue
            if found_size != size or (binding is not None and binding != expected_binding):
                findings.append(
                    _finding(
                        "VERIFY303",
                        "Changed flowchart panel image or semantic binding.",
                        unit.source,
                        part=target,
                    )
                )
            elif binding is None:
                findings.append(
                    _finding(
                        "VERIFY304",
                        "Flowchart image semantic binding is absent; panel contents cannot be associated offline.",
                        unit.source,
                        part=target,
                    )
                )
    return findings


def _template_notes(roots: dict[str, etree._Element]) -> dict[str, dict[str, tuple]]:
    result = {}
    for kind in ("footnote", "endnote"):
        part = note_part_path(roots, kind)
        if part not in roots:
            continue
        links = _hyperlink_targets(roots, part)
        entries = {}
        for item in roots[part].findall(qn(f"w:{kind}")):
            ident = item.get(qn("w:id"))
            if ident is None or item.get(qn("w:type")):
                continue
            tokens = _read_inlines(item, links)
            if tokens and isinstance(tokens[0], str):
                tokens = _merge_text((tokens[0].removeprefix(" "), *tokens[1:]))
            entries[ident] = tokens
        result[kind] = entries
    return result


def _story_bindings(roots: dict[str, etree._Element]) -> list[dict[tuple[str, str], str]]:
    result = []
    current = {}
    for section in roots[BODY].iter(qn("w:sectPr")):
        current = dict(current)
        for kind in ("header", "footer"):
            for reference in section.findall(qn(f"w:{kind}Reference")):
                current[kind, reference.get(qn("w:type"), "default")] = relationship_target(
                    roots, BODY, reference.get(qn("r:id"))
                )
        result.append(current)
    return result


def _story_units(root, links, *, replacement: tuple | None = None) -> tuple:
    if root is None:
        return (("paragraph", replacement),) if replacement else ()
    children = list(_body_children(root))
    first = next((node for node in children if node.tag == qn("w:p")), None)
    units = tuple(
        (
            "paragraph",
            replacement
            if node is first and replacement is not None
            else _read_inlines(node, links),
        )
        if node.tag == qn("w:p")
        else ("table", _read_table_content(node, links))
        for node in children
        if node.tag in {qn("w:p"), qn("w:tbl")}
    )
    if replacement is not None and first is None:
        units += (("paragraph", replacement),)
    return () if units == (("paragraph", ()),) else units


def _expected_story_override(config, kind, variant, heading_style):
    settings = getattr(config, kind)
    if variant != "default":
        return _expected_field_template(
            getattr(settings, "first_page_text" if variant == "first" else "even_page_text") or ""
        )
    if kind == "header":
        pieces = [settings.text] if settings.text else []
        if settings.document_title and config.title:
            pieces.append("{TITLE}")
        tokens = list(_expected_field_template(" — ".join(pieces)))
        if settings.section_title:
            if pieces:
                tokens.append(" — ")
            tokens.append(("field", ("STYLEREF", heading_style)))
        return _merge_text(tokens)
    tokens = list(_expected_field_template(settings.text or ""))
    fields = []
    if settings.page_x_of_y:
        fields = ["Page ", ("field", ("PAGE",)), " of ", ("field", ("NUMPAGES",))]
    elif settings.page_number:
        fields = [("field", ("PAGE",))]
        if settings.num_pages:
            fields += [" / ", ("field", ("NUMPAGES",))]
    elif settings.num_pages:
        fields = [("field", ("NUMPAGES",))]
    if fields and settings.text:
        tokens.append("  •  ")
    return _merge_text([*tokens, *fields])


def _math_signature(node: etree._Element) -> tuple:
    return (
        node.tag,
        tuple(sorted(node.attrib.items())),
        node.text if node.tag == qn("m:t") else None,
        tuple(
            _math_signature(child)
            for child in node
            if isinstance(child.tag, str) and etree.QName(child).localname not in {"rPr", "ctrlPr"}
        ),
    )


def _retained_native_signature(elements, roots, part, asset_digest) -> tuple:
    maths, pictures = [], []
    seen = set()
    external_images = {
        relation.get("Id"): relation.get("Target")
        for relation in _part_relationships(roots, part)
        if relation.get("Type") == RELATIONSHIP_TYPE.IMAGE
        and (relation.get("TargetMode") or "").lower() == "external"
    }
    for root in elements:
        direct_math = root.tag in {qn("m:oMath"), qn("m:oMathPara")}
        for paragraph in [root] if direct_math else root.iter(qn("w:p")):
            if paragraph in seen:
                continue
            seen.add(paragraph)
            for kind, node in _retained_objects(
                [paragraph] if direct_math else read_field_content(paragraph)
            ):
                if kind == "math":
                    maths.append(_math_signature(node))
                else:
                    blip = node.find(f"./{qn('pic:blipFill')}/{qn('a:blip')}")
                    target = (
                        relationship_target(roots, part, blip.get(qn("r:embed")))
                        if blip is not None
                        else ""
                    )
                    pictures.append(
                        (
                            asset_digest(target),
                            external_images.get(blip.get(qn("r:link")))
                            if blip is not None
                            else None,
                        )
                    )
    return tuple(maths), tuple(pictures)


def _retained_objects(items):
    for node in items:
        if isinstance(node, WordField):
            continue
        if node.tag == qn("m:oMath"):
            yield "math", node
        elif node.tag == qn("w:drawing"):
            yield from (("picture", picture) for picture in node.iter(qn("pic:pic")))
        elif node.tag == qn("w:sdt"):
            content = node.find(qn("w:sdtContent"))
            if content is not None:
                yield from _retained_objects(read_field_content(content))
        elif node.tag in {qn("w:hyperlink"), qn("m:oMathPara")}:
            yield from _retained_objects(read_field_content(node))


def _automatic_bookmark(name: str | None) -> bool:
    return bool(name and (name.startswith("_Toc") or name == "_GoBack"))


def _retained_linked_pictures(before, after):
    expected = [node for root in before for node in root.iter(qn("pic:pic"))]
    actual = [node for root in after for node in root.iter(qn("pic:pic"))]
    return {
        found
        for wanted, found in zip(expected, actual)
        if (blip := wanted.find(f"./{qn('pic:blipFill')}/{qn('a:blip')}")) is not None
        and blip.get(qn("r:link"))
    }


def _retained_bookmarks(elements, links, *, replacement=None, normalize_names=False) -> tuple:
    names = {}
    ignored = set()
    events = []
    offset = 0
    fields = 0
    first_paragraph = True

    def start(node, position):
        if _automatic_bookmark(node.get(qn("w:name"))):
            ignored.add(node.get(qn("w:id")))
            return
        name = len(names) if normalize_names else node.get(qn("w:name"))
        names[node.get(qn("w:id"))] = name
        events.append(("start", name, position))

    def end(node, position):
        if node.get(qn("w:id")) not in ignored:
            events.append(("end", names.get(node.get(qn("w:id"))), position))

    for root in elements:
        walker = etree.iterwalk(root, events=("start", "end"))
        for event, node in walker:
            if event == "end":
                if node.tag in {qn("w:p"), qn("w:tc"), qn("w:tr")}:
                    offset += 1
                continue
            if node.tag == qn("w:p") and first_paragraph:
                first_paragraph = False
                if replacement is not None:
                    width = sum(
                        len(token) if isinstance(token, str) else 1 for token in replacement
                    )
                    for marker in node.iter(qn("w:bookmarkStart")):
                        start(marker, offset)
                    for marker in node.iter(qn("w:bookmarkEnd")):
                        end(marker, offset + width)
                    offset += width
                    walker.skip_subtree()
                    continue
            if node.tag == qn("w:bookmarkStart"):
                start(node, offset)
            elif node.tag == qn("w:bookmarkEnd"):
                end(node, offset)
            elif node.tag == qn("w:fldChar"):
                kind = node.get(qn("w:fldCharType"))
                if kind == "begin":
                    if not fields:
                        offset += 1
                    fields += 1
                elif kind == "end":
                    fields = max(0, fields - 1)
            elif node.tag in {qn("m:oMath"), qn("w:drawing"), qn("w:fldSimple")}:
                if not fields:
                    offset += 1
                walker.skip_subtree()
            elif not fields and node.tag in {
                qn("w:tab"),
                qn("w:br"),
                qn("w:cr"),
                qn("w:softHyphen"),
                qn("w:noBreakHyphen"),
            }:
                offset += 1
            elif not fields and node.tag == qn("w:t"):
                offset += sum(
                    len(text)
                    for text in _read_inline_content([node], links)
                    if isinstance(text, str)
                )
    return tuple(events)


def _template_findings(template, expected, actual, roots, config, package, sections):
    findings = []

    def report(code, message, part):
        findings.append(VerificationFinding(code, message, part, template.source_file))

    actual_names = {
        marker.get(qn("w:name"))
        for root in roots.values()
        for marker in root.iter(qn("w:bookmarkStart"))
    }
    for part, root in template.roots.items():
        if any(
            not _automatic_bookmark(marker.get(qn("w:name")))
            and marker.get(qn("w:name")) not in actual_names
            for marker in root.iter(qn("w:bookmarkStart"))
        ):
            report("VERIFY303", "Missing retained template bookmark name.", part)

    with ZipFile(BytesIO(package)) as archive:
        assets = {}

        def digest(part):
            if part not in assets:
                assets[part] = (
                    sha256(archive.read(part)).hexdigest() if part in archive.namelist() else None
                )
            return assets[part]

        def retained(before, after, before_part, after_part, *, bookmarks=True):
            before = list(before)
            after = list(after)
            if _retained_native_signature(
                before, template.roots, before_part, template.assets.get
            ) != _retained_native_signature(after, roots, after_part, digest):
                report(
                    "VERIFY303",
                    "Changed or missing retained template equation, image payload, or image link.",
                    after_part,
                )
            if bookmarks and _retained_bookmarks(
                before, _hyperlink_targets(template.roots, before_part)
            ) != _retained_bookmarks(after, _hyperlink_targets(roots, after_part)):
                report(
                    "VERIFY303", "Changed or missing retained template bookmark range.", after_part
                )

        if all(wanted.key == found.key for wanted, found in zip(expected, actual)) and len(
            actual
        ) >= len(expected):
            retained(
                (unit.element for unit in expected if unit.element is not None),
                (unit.element for unit in actual[: len(expected)] if unit.element is not None),
                BODY,
                BODY,
            )
        for kind in ("footnote", "endnote"):
            before_part = note_part_path(template.roots, kind)
            after_part = note_part_path(roots, kind)
            if before_part in template.roots and after_part in roots:
                after_items = {node.get(qn("w:id")): node for node in roots[after_part]}
                linked = set()
                for before in template.roots[before_part]:
                    after = after_items.get(before.get(qn("w:id")))
                    if after is not None:
                        retained([before], [after], before_part, after_part)
                        linked.update(_retained_linked_pictures([before], [after]))
                if kind != config.notes.style:
                    findings.extend(_image_findings(roots, after_part, expected_links=linked))
        wanted_bindings = _story_bindings(template.roots) or [{}]
        found_bindings = _story_bindings(roots)
        checked = set()
        for index, found in enumerate(found_bindings):
            wanted = wanted_bindings[min(index, len(wanted_bindings) - 1)]
            for kind in ("header", "footer"):
                for variant in ("default", "first", "even"):
                    key = kind, variant
                    before_part, after_part = wanted.get(key, ""), found.get(key, "")
                    pair = before_part, after_part, kind, variant
                    if pair in checked:
                        continue
                    checked.add(pair)
                    before, after = template.roots.get(before_part), roots.get(after_part)
                    override = story_override(config, kind, variant)
                    replacement = (
                        _expected_story_override(config, kind, variant, template.heading_ref_style)
                        if override
                        else None
                    )
                    if _story_units(
                        before,
                        _hyperlink_targets(template.roots, before_part),
                        replacement=replacement,
                    ) != _story_units(after, _hyperlink_targets(roots, after_part)):
                        report(
                            "VERIFY303",
                            f"Changed or missing retained template {variant} {kind} content.",
                            after_part or BODY,
                        )

                    def remaining(root):
                        if root is None:
                            return []
                        children = list(root)
                        if override:
                            first = next((node for node in children if node.tag == qn("w:p")), None)
                            if first is not None:
                                children.remove(first)
                        return children

                    retained(
                        remaining(before),
                        remaining(after),
                        before_part,
                        after_part or BODY,
                        bookmarks=not override,
                    )
                    if override and _retained_bookmarks(
                        [before] if before is not None else [],
                        _hyperlink_targets(template.roots, before_part),
                        replacement=replacement,
                        normalize_names=True,
                    ) != _retained_bookmarks(
                        [after] if after is not None else [],
                        _hyperlink_targets(roots, after_part),
                        normalize_names=True,
                    ):
                        report(
                            "VERIFY303",
                            "Changed or missing template bookmark range after a story override.",
                            after_part or BODY,
                        )
                    if after is not None:
                        findings.extend(
                            _image_findings(
                                roots,
                                after_part,
                                expected_links=_retained_linked_pictures(
                                    remaining(before), remaining(after)
                                ),
                            )
                        )
        properties = list(roots[BODY].iter(qn("w:sectPr")))
        original_properties = list(template.roots[BODY].iter(qn("w:sectPr")))

        def enabled(root, name):
            node = root.find(qn(f"w:{name}")) if root is not None else None
            return node is not None and node.get(qn("w:val"), "1").lower() not in {
                "0",
                "false",
                "off",
            }

        def number(node, name):
            try:
                return int(node.get(qn(f"w:{name}"), "-1")) if node is not None else -1
            except ValueError:
                return -1

        for index, (wanted, found) in enumerate(zip(sections, properties)):
            page = found.find(qn("w:pgSz"))
            margins = found.find(qn("w:pgMar"))
            values = tuple(
                number(node, name)
                for node, name in (
                    (page, "w"),
                    (page, "h"),
                    *((margins, name) for name in ("top", "bottom", "left", "right")),
                )
            )
            if wanted.page is not None and wanted.page != values:
                report(
                    "VERIFY303",
                    f"Changed template page dimensions or margins in Word section {index + 1}.",
                    BODY,
                )
            original = (
                original_properties[min(index, len(original_properties) - 1)]
                if original_properties
                else None
            )
            first_page = (
                enabled(original, "titlePg")
                or config.header.different_first_page
                or config.footer.different_first_page
            )
            if enabled(found, "titlePg") != first_page:
                report(
                    "VERIFY303",
                    f"Changed first-page header/footer visibility in Word section {index + 1}.",
                    BODY,
                )
        relation_type = (
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings"
        )
        before_settings = document_part_path(template.roots, relation_type)
        after_settings = document_part_path(roots, relation_type)
        odd_even = (
            enabled(template.roots.get(before_settings), "evenAndOddHeaders")
            or config.header.different_odd_even
            or config.footer.different_odd_even
        )
        if enabled(roots.get(after_settings), "evenAndOddHeaders") != odd_even:
            report(
                "VERIFY303",
                "Changed odd/even header/footer visibility.",
                after_settings or "word/_rels/document.xml.rels",
            )
        unsupported = {
            qn(f"w:{name}")
            for name in (
                "altChunk",
                "object",
                "pict",
                "txbxContent",
                "customXml",
                "ins",
                "del",
                "moveTo",
                "moveFrom",
                "subDoc",
                "comments",
                "sym",
                "ptab",
                "sectPrChange",
                "pPrChange",
                "rPrChange",
                "tblPrChange",
                "trPrChange",
                "tcPrChange",
            )
        }
        for part, root in template.roots.items():
            if any(node.tag in unsupported for node in root.iter()) or any(
                True for _ in root.iter(f"{{{C}}}chart")
            ):
                report(
                    "VERIFY304",
                    "This template contains native content outside the current checked scope.",
                    part,
                )
            container = root.find(qn("w:body")) if part == BODY else root
            if (
                container is not None
                and root.tag in {qn("w:document"), qn("w:hdr"), qn("w:ftr")}
                and any(
                    child.tag
                    not in {
                        qn("w:p"),
                        qn("w:tbl"),
                        qn("w:sectPr"),
                        qn("m:oMath"),
                        qn("m:oMathPara"),
                    }
                    for child in _body_children(container)
                )
            ):
                report(
                    "VERIFY304",
                    "Template story contains block content outside the current checked scope.",
                    part,
                )
    return findings


def _expected_front_matter(config: RenderConfig) -> list[_Unit]:
    units: list[_Unit] = []

    def text(kind: str, value: str) -> None:
        units.append(_Unit(kind, _layout_cell_tokens(value)))

    title_page = config.title_page
    if title_page.enabled and (config.title or title_page.subtitle or title_page.organization):
        text("title", config.title or "Untitled Document")
        if title_page.subtitle:
            text("subtitle", title_page.subtitle)
        if config.author:
            text("paragraph", config.author)
        if title_page.organization:
            text("paragraph", title_page.organization)
        units.append(_Unit("paragraph", _expected_field_template(title_page.date or "{DATE}")))
        if title_page.page_break_after:
            units.append(_Unit("paragraph", (("page-break",),)))
    abstract = config.abstract
    if abstract.text:
        units.append(_Unit("heading", (1, None, _layout_cell_tokens(abstract.title))))
        text("paragraph", abstract.text)
    if abstract.keywords:
        text("paragraph", abstract.keywords_label + ": " + ", ".join(abstract.keywords))
    if config.toc.enabled:
        if config.toc.title:
            text("paragraph", config.toc.title)
        minimum = max(1, min(9, int(config.toc.min_level)))
        maximum = max(minimum, min(9, int(config.toc.max_level)))
        units.extend(
            (
                _Unit(
                    "table of contents",
                    (("TOC", r"\o", f"{minimum}-{maximum}", r"\h", r"\z", r"\u"), (), ()),
                ),
                _Unit("paragraph", ()),
            )
        )
    return units


def _expected_field_template(text: str) -> tuple:
    text = clean_xml_text(text)
    tokens = []
    start = 0
    for match in _FIELD_TOKEN_RE.finditer(text):
        tokens.extend(_layout_cell_tokens(text[start : match.start()]))
        name = match[1].upper()
        words: tuple[str, ...]
        if name in {"DATE", "CREATEDATE", "SAVEDATE"}:
            words = (name, r"\@", "MMMM d, yyyy")
        elif name in {"TITLE", "SUBJECT"}:
            words = ("DOCPROPERTY", name.title())
        elif name.startswith("DOCPROPERTY:"):
            words = ("DOCPROPERTY", name.split(":", 1)[1].strip())
        elif name == "FILENAME":
            words = (name, r"\p")
        else:
            words = (name,)
        tokens.append(("field", words))
        start = match.end()
    tokens.extend(_layout_cell_tokens(text[start:]))
    return _merge_text(tokens)


def _equation_findings(
    expected: list[tuple[str, Node]],
    container: etree._Element,
    part: str,
    *,
    excluded: set[etree._Element] | None = None,
) -> Iterator[VerificationFinding]:
    if not expected:
        return
    rendered = []
    seen = set()
    for equation in container.iter(qn("m:oMath")):
        paragraph = next(equation.iterancestors(qn("w:p")), None)
        if paragraph is None or paragraph in seen:
            continue
        seen.add(paragraph)
        parents = tuple(paragraph.iterancestors())
        if any(parent.tag in {qn("w:txbxContent"), qn("w:fldSimple")} for parent in parents):
            continue
        if excluded and (paragraph in excluded or any(parent in excluded for parent in parents)):
            continue
        rendered.extend(_equations_outside_fields(read_field_content(paragraph)))
    if len(rendered) != len(expected):
        # The ordered content check reports missing or added math objects.
        return
    for (latex, node), equation in zip(expected, rendered, strict=True):
        try:
            normalized = normalize_equation(latex).text
            validate_omml(equation)
        except UnsupportedLatexError as exc:
            yield _finding("VERIFY303", str(exc), node, part=part)
        else:
            required = {
                _NATIVE_MATH[command]
                for command in _TEX_COMMAND.findall(normalized)
                if command in _NATIVE_MATH
            }
            if not source_tokens_preserved(normalized, equation):
                yield _finding(
                    "VERIFY303",
                    "Native equation lost a source identifier or numeral.",
                    node,
                    part=part,
                )
            elif not source_matrices_preserved(normalized, equation):
                yield _finding(
                    "VERIFY303",
                    "Native equation lost an alignment array or matrix layout.",
                    node,
                    part=part,
                )
            elif not explicit_nary_limits_preserved(normalized, equation):
                yield _finding(
                    "VERIFY303",
                    "Native equation changed a large operator's explicit limit placement.",
                    node,
                    part=part,
                )
            elif not source_phantoms_preserved(normalized, equation):
                yield _finding(
                    "VERIFY303",
                    "Native equation changed phantom or smash spacing.",
                    node,
                    part=part,
                )
            elif required and not required.issubset(
                etree.QName(element).localname for element in visible_omml(equation)
            ):
                yield _finding(
                    "VERIFY303",
                    "Native equation lost a fraction or radical structure.",
                    node,
                    part=part,
                )


def _finding(
    code: str, message: str, node: Node | None = None, *, part: str = BODY
) -> VerificationFinding:
    source = node.source if node else None
    return VerificationFinding(
        code,
        message,
        part,
        source_file=source.file if source else None,
        line=source.line if source else None,
    )


def _describe(units: list[_Unit]) -> str:
    if not units:
        return "end of document"
    first = units[0]
    extra = f" and {len(units) - 1} more" if len(units) > 1 else ""
    return f"{first.kind} {repr(first.content)[:150]}{extra}"


def _replacement_message(expected: list[_Unit], actual: list[_Unit]) -> str:
    if len(expected) == len(actual) == 1 and expected[0].kind == actual[0].kind == "list":
        if expected[0].numbering != actual[0].numbering:
            return f"Word list marker changed. Expected {expected[0].numbering}, found {actual[0].numbering}."
    if len(expected) == len(actual) == 1 and expected[0].kind == actual[0].kind:
        kind = expected[0].kind
        field_index = {"caption": 2, "numbered equation": 1}.get(kind)
        if field_index is not None:
            wanted, found = expected[0].content[field_index], actual[0].content[field_index]
        elif kind == "section counters":
            wanted, found = expected[0].content, actual[0].content
        else:
            wanted = found = ()
        for before, after in zip_longest(wanted, found):
            if before != after:
                before_text = " ".join(before)[:150] if before else "no field"
                after_text = " ".join(after)[:150] if after else "no field"
                return (
                    f"Word {kind} instructions changed. Expected {before_text}, found {after_text}."
                )
    if len(expected) == len(actual) == 1 and expected[0].kind == actual[0].kind == "table":
        columns, rows = expected[0].content
        found_columns, found_rows = actual[0].content
        if columns != found_columns:
            return f"Expected {columns} table columns, found {found_columns}."
        if len(rows) != len(found_rows):
            return f"Expected {len(rows)} table rows, found {len(found_rows)}."
        for index, (row, found_row) in enumerate(zip(rows, found_rows, strict=True), 1):
            header, cells = row
            found_header, found_cells = found_row
            if header != found_header:
                return f"Table row {index} repeat-header setting changed."
            if len(cells) != len(found_cells):
                return f"Table row {index} has {len(found_cells)} cells, expected {len(cells)}."
            column = 1
            for cell, found_cell in zip(cells, found_cells, strict=True):
                if cell[:2] != found_cell[:2]:
                    return f"Table row {index}, column {column} span or merge changed."
                if cell[2] != found_cell[2]:
                    wanted_text = repr(cell[2])[:150]
                    found_text = repr(found_cell[2])[:150]
                    return (
                        f"Table row {index}, column {column} content changed. "
                        f"Expected {wanted_text}, found {found_text}."
                    )
                column += cell[0]
    return f"Expected {_describe(expected)}, found {_describe(actual)}."


def _changed_part(expected, actual, roots) -> str:
    if (
        expected
        and len(expected) == len(actual)
        and all(
            before.kind == after.kind == "list" and before.content == after.content
            for before, after in zip(expected, actual)
        )
    ):
        return document_part_path(roots, RELATIONSHIP_TYPE.NUMBERING) or BODY
    return BODY


def _equations_outside_fields(
    items: Iterable[etree._Element | WordField],
) -> Iterator[etree._Element]:
    for node in items:
        if isinstance(node, WordField):
            continue
        if node.tag == qn("m:oMath"):
            yield node
        elif node.tag in {qn("w:hyperlink"), qn("m:oMathPara")}:
            yield from _equations_outside_fields(read_field_content(node))
        elif node.tag == qn("w:sdt"):
            content = node.find(qn("w:sdtContent"))
            if content is not None:
                yield from _equations_outside_fields(read_field_content(content))


def _chart_findings(
    roots: dict[str, etree._Element],
    expected: list[block.ChartBlock],
    config: RenderConfig,
    package: bytes,
    *,
    skip: int = 0,
) -> list[VerificationFinding]:
    charts = roots[BODY].xpath(".//c:chart", namespaces={"c": C})[skip:]
    chart_targets = {
        relation.get("Id"): relation.get("Target", "")
        for relation in _part_relationships(roots, BODY)
        if relation.get("Type") == CHART_REL
    }
    findings = []
    for index, chart in enumerate(charts):
        rid = chart.get(f"{{{R}}}id")
        target = relationship_target(roots, BODY, rid) if rid in chart_targets else ""
        chart_root = roots.get(target)
        if chart_root is None or chart_root.find(f".//{{{C}}}plotArea//{{{C}}}ser") is None:
            findings.append(
                VerificationFinding("VERIFY303", "Missing native ChartML plot or series.", target)
            )
            continue
        path = PurePosixPath(target)
        chart_rels = roots.get(str(path.parent / "_rels" / (path.name + ".rels")))
        data = chart_root.find(f".//{{{C}}}externalData")
        external_id = data.get(f"{{{R}}}id") if data is not None else None
        if (
            chart_rels is None
            or not external_id
            or not any(
                relation.get("Id") == external_id
                and relation.get("Type") == PACKAGE_REL
                and (relation.get("TargetMode") or "").lower() != "external"
                for relation in chart_rels
            )
        ):
            findings.append(
                VerificationFinding("VERIFY303", "Missing chart workbook binding.", target)
            )
            continue
        if index >= len(expected):
            continue
        node = expected[index]
        entry = prepare_chart_entry(node, config, DiagnosticReporter())
        issue = chart_data_issue(chart_root, entry)
        if issue:
            findings.append(_finding("VERIFY303", issue, node, part=target))
        relation = next(relation for relation in chart_rels if relation.get("Id") == external_id)
        workbook_target = relation.get("Target", "")
        workbook_part = posixpath.normpath(
            workbook_target.lstrip("/")
            if workbook_target.startswith("/")
            else str(path.parent / workbook_target)
        )
        with ZipFile(BytesIO(package)) as archive:
            if workbook_part not in archive.namelist():
                findings.append(
                    _finding("VERIFY303", "Chart workbook is missing.", node, part=workbook_part)
                )
                continue
            workbook_blob = archive.read(workbook_part)
        issue = workbook_data_issue(workbook_blob, entry, config.validation)
        if issue:
            findings.append(_finding("VERIFY303", issue, node, part=workbook_part))
    return findings


def _part_relationships(roots: dict[str, etree._Element], part: str) -> Iterator[etree._Element]:
    path = PurePosixPath(part)
    relationships = roots.get(str(path.parent / "_rels" / (path.name + ".rels")))
    if relationships is not None:
        yield from relationships


def _hyperlink_targets(roots: dict[str, etree._Element], part: str) -> dict:
    return {
        rel.get("Id"): rel.get("Target")
        for rel in _part_relationships(roots, part)
        if rel.get("Type") == RELATIONSHIP_TYPE.HYPERLINK
        and (rel.get("TargetMode") or "").lower() == "external"
    }


def _image_findings(
    roots: dict[str, etree._Element], part: str, *, expected_links: set | None = None
) -> Iterator[VerificationFinding]:
    embedded_ids = {
        relation.get("Id")
        for relation in _part_relationships(roots, part)
        if relation.get("Id")
        and relation.get("Type") == RELATIONSHIP_TYPE.IMAGE
        and relation.get("Target")
        and (relation.get("TargetMode") or "").lower() != "external"
    }
    external_ids = {
        relation.get("Id")
        for relation in _part_relationships(roots, part)
        if relation.get("Type") == RELATIONSHIP_TYPE.IMAGE
        and (relation.get("TargetMode") or "").lower() == "external"
    }
    for picture in roots[part].iter(qn("pic:pic")):
        blip = picture.find(f"./{qn('pic:blipFill')}/{qn('a:blip')}")
        if (
            expected_links
            and picture in expected_links
            and blip is not None
            and blip.get(qn("r:link")) in external_ids
        ):
            yield VerificationFinding(
                "VERIFY304", "Externally linked picture contents cannot be checked offline.", part
            )
            continue
        if blip is None or blip.get(qn("r:embed")) not in embedded_ids:
            yield VerificationFinding(
                "VERIFY303", "Picture is missing an embedded image binding.", part
            )


def _merge_text(tokens) -> tuple:
    merged: list = []
    text: list[str] = []
    for token in tokens:
        if isinstance(token, str):
            if token:
                text.append(token)
        else:
            if text:
                merged.append("".join(text))
                text.clear()
            merged.append(token)
    if text:
        merged.append("".join(text))
    return tuple(merged)


def _layout_cell_tokens(text: str) -> tuple:
    return _merge_text(
        ("break",) if part in {"\n", "\r"} else part
        for part in re.split(r"([\r\n])", clean_xml_text(text))
    )


def _plain_grid_content(rows: list[list[str]]) -> tuple:
    return len(rows[0]), tuple(
        (False, tuple((1, None, _layout_cell_tokens(cell)) for cell in row)) for row in rows
    )


def _expected_text_layout(node: block.CodeBlock, cell_limit: int) -> list[_Unit] | None:
    kind = text_layout_kind(node)
    if kind is None:
        return None
    if kind == "structured":
        rows, weights, placements = parse_layout_table(node, cell_limit)
        columns = len(weights)
        cells = tuple(
            (
                False,
                tuple(
                    (
                        entry.span,
                        entry.merge,
                        _layout_cell_tokens(row[entry.column]) if entry.cell is not None else (),
                    )
                    for entry in grid
                ),
            )
            for row, grid in zip(rows, iter_grid_rows(columns, placements), strict=True)
        )
        return [_Unit("table", (columns, cells), node)]
    if kind == "ruled":
        return [_Unit("table", _plain_grid_content(parse_ruled_rows(node.code)), node)]

    fields, addresses, signatures = parse_text_form(node.code)
    field_tokens: list = []
    for index, field in enumerate(fields):
        if index:
            field_tokens.append(("paragraph-break",))
        field_tokens.extend(_layout_cell_tokens(field))
    photo = ("table", *_plain_grid_content([[FORM_PHOTO_LABEL]]))
    form = (2, ((False, ((1, None, tuple(field_tokens)), (1, None, (photo,)))),))
    units = [_Unit("table", form, node)]
    if addresses:
        units.append(_Unit("table", _plain_grid_content(addresses), node))
    units.extend(
        _Unit("paragraph", _layout_cell_tokens(signature), node) for signature in signatures
    )
    return units


def _plain_text(nodes) -> str:
    return clean_xml_text(
        "".join(
            item.alt if isinstance(item, inline.Image) else item
            for item in inline.link_content(nodes)
        )
    )


def _section_finding(
    expected: list[_SectionStart], actual: list[tuple[int, str, str]], unit_count: int
) -> VerificationFinding | None:
    for index, (section, found) in enumerate(zip_longest(expected, actual)):
        if section is None or found is None:
            return _finding(
                "VERIFY303",
                f"Expected {len(expected)} Word sections, found {len(actual)}.",
                section.source if section else None,
            )
        following = expected[index + 1] if index + 1 < len(expected) else None
        end = following.offset if following else unit_count
        actual_end, orientation, break_type = found
        if actual_end != end:
            detail = f"expected the end after body unit {end}, found it after {actual_end}"
            source = following.source if following else section.source
        elif orientation != section.orientation:
            detail = f"expected {section.orientation} orientation, found {orientation}"
            source = section.source
        elif index and break_type != section.break_type:
            detail = f"expected a {section.break_type} break, found {break_type}"
            source = section.source
        else:
            continue
        return _finding("VERIFY303", f"Word section {index + 1}: {detail}.", source)
    return None


def _section_end(offset: int, properties: etree._Element) -> tuple[int, str, str]:
    page = properties.find("w:pgSz", NS)
    section_type = properties.find("w:type", NS)
    break_type = (
        section_type.get(f"{{{W}}}val", "nextPage") if section_type is not None else "nextPage"
    )
    if page is None:
        return offset, "missing page size", break_type
    orientation = page.get(f"{{{W}}}orient", "portrait")
    try:
        width, height = int(page.get(f"{{{W}}}w", "")), int(page.get(f"{{{W}}}h", ""))
    except ValueError:
        return offset, "invalid page dimensions", break_type
    if min(width, height) <= 0 or orientation != ("landscape" if width > height else "portrait"):
        return offset, "orientation inconsistent with page dimensions", break_type
    return offset, orientation, break_type


class _ListNumbering:
    def __init__(self, roots):
        part = document_part_path(roots, RELATIONSHIP_TYPE.NUMBERING)
        root = roots.get(part)
        self.numbers = (
            {node.get(qn("w:numId")): node for node in root.findall(qn("w:num"))}
            if root is not None
            else {}
        )
        self.abstracts = (
            {node.get(qn("w:abstractNumId")): node for node in root.findall(qn("w:abstractNum"))}
            if root is not None
            else {}
        )
        self.levels: dict[tuple[str | None, int], tuple[str, int, bool]] = {}
        self.counts: dict[str | None, dict[int, int]] = {}

    @staticmethod
    def _value(parent, child, default):
        node = parent.find(qn(child)) if parent is not None else None
        return node.get(qn("w:val"), default) if node is not None else default

    def marker(self, paragraph, level):
        number_id = self._value(paragraph.find("w:pPr/w:numPr", NS), "w:numId", None)
        key = number_id, level
        if key not in self.levels:
            number = self.numbers.get(number_id)
            abstract_id = self._value(number, "w:abstractNumId", None)
            abstract = self.abstracts.get(abstract_id)
            override = (
                number.find(f"w:lvlOverride[@w:ilvl='{level}']", NS) if number is not None else None
            )
            definition = override.find(qn("w:lvl")) if override is not None else None
            if definition is None and abstract is not None:
                definition = abstract.find(f"w:lvl[@w:ilvl='{level}']", NS)
            format_name = self._value(definition, "w:numFmt", "missing")
            text = self._value(definition, "w:lvlText", "")
            start = self._value(
                override, "w:startOverride", self._value(definition, "w:start", "1")
            )
            try:
                start = int(start)
            except ValueError:
                format_name, start = "invalid", 1
            label = bool(text.strip()) if format_name == "bullet" else f"%{level + 1}" in text
            self.levels[key] = format_name, start, label
        format_name, start, label = self.levels[key]
        counts = self.counts.setdefault(number_id, {})
        for deeper in list(counts):
            if deeper > level:
                counts.pop(deeper)
        value = counts.get(level, start - 1) + 1
        counts[level] = value
        return format_name, value if format_name != "bullet" else None, label


def _read_body(
    roots: dict[str, etree._Element],
    styles: ParagraphStyleReader,
    bibliography_bookmarks: set[str] | None = None,
    *,
    style_roles: dict[str, str] | None = None,
) -> tuple[list[_Unit], list[tuple[int, str, str]], list[str], set[etree._Element]]:
    links = _hyperlink_targets(roots, BODY)
    numbering = _ListNumbering(roots)
    body = roots[BODY].find(f"{{{W}}}body")
    if body is None:
        return [], [], [], set()
    starts = {}
    bookmarks = {}
    bookmark_ends = {}
    for marker in body.iter(qn("w:bookmarkStart"), qn("w:bookmarkEnd")):
        ident = marker.get(qn("w:id"))
        if ident is None:
            continue
        if marker.tag == qn("w:bookmarkStart"):
            starts[ident] = marker
        elif (start := starts.pop(ident, None)) is not None:
            bookmarks[start] = start.get(qn("w:name"))
            bookmark_ends[start] = marker
    result: list[_Unit] = []
    section_ends = []
    children = list(_body_children(body))
    tocs, coverage = _toc_ranges(body, children, links)
    toc_end = -1
    toc_content = set()
    pending = None
    for index, child in enumerate(children):
        if pending is not None:
            section_ends.append(_section_end(len(result), pending))
            pending = None
        if index in tocs:
            toc_end, content = tocs[index]
            result.append(_Unit("table of contents", content, element=child))
        if index <= toc_end:
            toc_content.add(child)
            if child.tag == qn("w:p"):
                pending = child.find("w:pPr/w:sectPr", NS)
            continue
        if child.tag == f"{{{W}}}sectPr":
            section_ends.append(_section_end(len(result), child))
        if child.tag == f"{{{W}}}tbl":
            fields = tuple(read_field_instructions(child))
            if any(words[:2] == ("SEQ", "Equation") for words in fields):
                mark = child.find(".//w:bookmarkStart", NS)
                name = bookmarks.get(mark)
                equations = child.xpath(".//m:oMath", namespaces=NS)
                result.append(
                    _Unit(
                        "numbered equation",
                        (name, fields) if len(equations) == 1 else (name, fields, len(equations)),
                        element=child,
                    )
                )
                continue
            result.append(_Unit("table", _read_table_content(child, links), element=child))
        elif child.tag in {qn("m:oMath"), qn("m:oMathPara")}:
            content = (("math",),) if child.tag == qn("m:oMath") else _read_inlines(child, links)
            result.append(_Unit("paragraph", content, element=child))
        elif child.tag == f"{{{W}}}p":
            pending = child.find("w:pPr/w:sectPr", NS)
            style = child.find("w:pPr/w:pStyle", NS)
            name = style.get(f"{{{W}}}val", "") if style is not None else ""
            name = (style_roles or {}).get(name, name)
            hidden_fields = child.find("w:r/w:rPr/w:vanish", NS) is not None and (
                child.find("w:r/w:instrText", NS) is not None
                or child.find("w:fldSimple", NS) is not None
            )
            instructions: list[tuple[str, ...]] | None = (
                [] if name == "MDCaption" or hidden_fields else None
            )
            tokens = _read_inlines(
                child, links, fields=instructions, include_field_values=name == "MDCaption"
            )
            before, after = child.getprevious(), child.getnext()
            if (
                len(child) == 0
                and before is not None
                and before.tag == f"{{{W}}}tbl"
                and after is not None
                and after.tag == f"{{{W}}}sectPr"
            ):
                # Word adds an empty final paragraph when saving a document ending in a table.
                continue
            if (
                not tokens
                and before is not None
                and after is not None
                and before.tag == after.tag == f"{{{W}}}tbl"
            ):
                spacing = child.find("w:pPr/w:spacing", NS)
                if spacing is not None and spacing.get(f"{{{W}}}line") == "20":
                    continue
            heading = styles.outline_level(child)
            level = child.find("w:pPr/w:numPr/w:ilvl", NS)
            if heading is not None:
                # Word inserts hidden TOC/caret bookmarks alongside the source bookmark.
                bookmark = next(
                    (
                        bookmark_name
                        for marker in child.findall("w:bookmarkStart", NS)
                        if (bookmark_name := bookmarks.get(marker))
                        and not bookmark_name.startswith("_")
                    ),
                    None,
                )
                result.append(_Unit("heading", (heading + 1, bookmark, tokens), element=child))
            elif name in {"MDTitle", "Title", "MDSubtitle", "Subtitle"}:
                kind = "subtitle" if name.lower().endswith("subtitle") else "title"
                result.append(_Unit(kind, tokens, element=child))
            elif name == "MDCaption":
                mark = child.find("w:bookmarkStart", NS)
                result.append(
                    _Unit(
                        "caption",
                        (tokens, bookmarks.get(mark), tuple(instructions or ())),
                        element=child,
                    )
                )
            elif hidden_fields:
                if instructions and any(words[:1] == ("SEQ",) for words in instructions):
                    result.append(_Unit("section counters", tuple(instructions), element=child))
            elif tokens and isinstance(tokens[0], tuple) and tokens[0][:1] == ("checkbox",):
                checked, tokens = tokens[0][1], tokens[1:]
                if tokens and isinstance(tokens[0], str):
                    tokens = (tokens[0].removeprefix(" "), *tokens[1:])
                result.append(_Unit("task", (checked, tokens), element=child))
            elif level is not None:
                result.append(
                    _Unit(
                        "list",
                        (int(level.get(f"{{{W}}}val", "0")), tokens),
                        element=child,
                        numbering=numbering.marker(child, int(level.get(qn("w:val"), "0"))),
                    )
                )
            elif bibliography_bookmarks and (
                bookmark := _bibliography_bookmark(
                    child, bookmarks, bookmark_ends, bibliography_bookmarks
                )
            ):
                result.append(_Unit("bibliography entry", (bookmark, tokens), element=child))
            elif tokens or pending is None:
                result.append(_Unit("paragraph", tokens, element=child))
    return result, section_ends, coverage, toc_content


def _body_children(parent):
    for child in parent:
        if not isinstance(child.tag, str):
            continue
        if child.tag == qn("w:sdt"):
            content = child.find("w:sdtContent", NS)
            if content is not None:
                yield from _body_children(content)
        else:
            yield child


def _toc_ranges(body, children, links):
    positions = {child: index for index, child in enumerate(children)}
    ranges = {}
    coverage = []
    for field in read_story_fields(body):
        if field.words[:1] != ("TOC",):
            continue
        first = (
            next(field.begin.iterancestors(qn("w:p")), None) if field.begin is not None else None
        )
        last = next(field.end.iterancestors(qn("w:p")), None) if field.end is not None else None
        if first not in positions or last not in positions:
            coverage.append(
                "TOC field boundaries outside body paragraphs have incomplete coverage."
            )
            continue
        before = [
            node for child in first for node in (child if child.tag == qn("w:r") else (child,))
        ]
        after = [node for child in last for node in (child if child.tag == qn("w:r") else (child,))]
        if field.begin not in before or field.end not in after:
            coverage.append("Nested TOC field boundaries have incomplete coverage.")
            continue
        prefix = _toc_boundary(before[: before.index(field.begin)], links)
        suffix = _toc_boundary(after[after.index(field.end) + 1 :], links)
        content = (field.words, prefix, suffix)
        if positions[first] in ranges:
            prior_end, prior = ranges[positions[first]]
            ranges[positions[first]] = (
                max(prior_end, positions[last]),
                (*prior, ("additional TOC", content)),
            )
        else:
            ranges[positions[first]] = (positions[last], content)
    return ranges, coverage


def _toc_boundary(nodes, links):
    fields = []
    tokens = _merge_text(_read_inline_content(read_field_content(nodes), links, fields, True))
    return (*tokens, ("fields", tuple(fields))) if fields else tokens


def _bibliography_bookmark(paragraph, bookmarks, ends, expected: set[str]) -> str | None:
    visible = {qn(tag) for tag in ("w:t", "w:br", "w:tab", "w:drawing", "m:oMath")}
    for start in paragraph.findall("w:bookmarkStart", NS):
        name = bookmarks.get(start)
        end = ends.get(start)
        if name not in expected or end is None or end.getparent() is not paragraph:
            continue
        children = list(paragraph)
        outside = children[: children.index(start)] + children[children.index(end) + 1 :]
        if not any(node.tag in visible for child in outside for node in child.iter()):
            return name
    return None


def _word_span(element) -> int:
    if element is None:
        return 1
    try:
        return int(element.get(f"{{{W}}}val", "1"))
    except ValueError:
        return 0


def _read_table_content(table: etree._Element, links: dict) -> tuple:
    rows = []
    for row in table.findall("w:tr", NS):
        cells = []
        for cell in row.findall("w:tc", NS):
            span = cell.find("w:tcPr/w:gridSpan", NS)
            merge = cell.find("w:tcPr/w:vMerge", NS)
            cells.append(
                (
                    _word_span(span),
                    merge.get(f"{{{W}}}val", "continue") if merge is not None else None,
                    _read_cell_content(cell, links),
                )
            )
        header = row.find("w:trPr/w:tblHeader", NS)
        repeated = header is not None and header.get(f"{{{W}}}val", "1") not in {
            "0",
            "false",
            "off",
        }
        rows.append((repeated, tuple(cells)))
    columns = len(table.findall("w:tblGrid/w:gridCol", NS))
    return columns, tuple(rows)


def _read_cell_content(cell: etree._Element, links: dict) -> tuple:
    tokens = []
    previous_paragraph = False
    for child in cell:
        if child.tag == f"{{{W}}}p":
            if previous_paragraph:
                tokens.append(("paragraph-break",))
            tokens.extend(_read_inlines(child, links))
            previous_paragraph = True
        elif child.tag == f"{{{W}}}tbl":
            tokens.append(("table", *_read_table_content(child, links)))
            previous_paragraph = False
    return _merge_text(tokens)


def _read_inlines(
    parent: etree._Element,
    links: dict,
    *,
    fields: list[tuple[str, ...]] | None = None,
    include_field_values: bool = False,
) -> tuple:
    return _merge_text(
        _read_inline_content(read_field_content(parent), links, fields, include_field_values)
    )


def _read_inline_content(items, links, fields=None, include_field_values=False) -> list:
    tokens: list = []
    for node in items:
        if isinstance(node, WordField):
            if fields is not None:
                fields.append(node.words)
                if include_field_values:
                    tokens.extend(_read_inline_content(node.result, links))
            elif node.words[:1] == ("REF",):
                tokens.append(
                    ("ref", *node.words[1:], _merge_text(_read_inline_content(node.result, links)))
                )
            else:
                tokens.append(("field", node.words))
        elif node.tag == f"{{{W}}}t":
            run = node.getparent()
            font = run.find("w:rPr/w:rFonts", NS) if run is not None else None
            text = node.text or ""
            if (
                text == INLINE_MATH_SEPARATOR
                and run is not None
                and run.find("w:rPr/w:noProof", NS) is not None
            ):
                before, after = run.getprevious(), run.getnext()
                if (
                    before is not None
                    and after is not None
                    and before.tag == after.tag == f"{{{M}}}oMath"
                ):
                    continue
            if (
                font is not None
                and font.get(f"{{{W}}}ascii", "").casefold() == LEGACY_BANGLA_FONT.casefold()
            ):
                text = decode_bijoy(text)
            tokens.append(text)
        elif node.tag in {f"{{{W}}}br", f"{{{W}}}cr"}:
            tokens.append(("page-break",) if node.get(f"{{{W}}}type") == "page" else ("break",))
        elif node.tag == qn("w:softHyphen"):
            tokens.append("\u00ad")
        elif node.tag == qn("w:noBreakHyphen"):
            tokens.append("\u2011")
        elif node.tag == f"{{{W}}}tab":
            tokens.append("\t")
        elif node.tag == f"{{{M}}}oMath":
            tokens.append(("math",))
        elif node.tag == f"{{{W}}}hyperlink":
            anchor = node.get(f"{{{W}}}anchor")
            href = "#" + anchor if anchor else links.get(node.get(f"{{{R}}}id"))
            tokens.append(("link", href, _read_inlines(node, links)))
        elif node.tag == f"{{{W}}}drawing":
            if node.find(f".//{{{C}}}chart") is not None:
                tokens.append(("chart",))
            else:
                prop = node.find(".//wp:docPr", NS)
                tokens.append(("image", prop.get("descr", "") if prop is not None else ""))
        elif node.tag in {f"{{{W}}}footnoteReference", f"{{{W}}}endnoteReference"}:
            kind = etree.QName(node).localname.removesuffix("Reference")
            tokens.append(("note", kind, node.get(f"{{{W}}}id")))
        elif node.tag in {f"{{{W}}}p", f"{{{M}}}oMathPara"}:
            tokens.extend(
                _read_inlines(node, links, fields=fields, include_field_values=include_field_values)
            )
        elif node.tag == qn("w:sdt"):
            checkbox = node.find("w:sdtPr/w14:checkbox", NS)
            if checkbox is not None:
                checked = checkbox.find(qn("w14:checked"))
                tokens.append(
                    (
                        "checkbox",
                        checked is not None
                        and checked.get(qn("w14:val"), "0").lower() in {"1", "true", "on"},
                    )
                )
                continue
            content = node.find(qn("w:sdtContent"))
            if content is not None:
                tokens.extend(
                    _read_inlines(
                        content, links, fields=fields, include_field_values=include_field_values
                    )
                )
    return tokens
