"""The Word renderer: shared state, orchestration, and text policy.

Per-surface work lives in sibling modules (``front_matter``, ``text_blocks``,
``tables``, ``figures``, ...), which receive this renderer and are the only way
Word content is produced. This module owns the per-render state, the block
dispatch table, the inline engine, and the one place that decides text
direction and run fonts — see ``docs/ARCHITECTURE.md``.
"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.run import Run

from mddocx.ast.base import Document
from mddocx.ast.block import (
    BibliographyBlock,
    BlockQuote,
    BulletList,
    Callout,
    ChartBlock,
    CodeBlock,
    DataTableBlock,
    DefinitionList,
    Heading,
    HorizontalRule,
    ImageBlock,
    MathBlock,
    OrderedList,
    PageBreak,
    Paragraph,
    SectionBreak,
    Table,
)
from mddocx.ast.inline import (
    Citation,
    Comment,
    CrossReference,
    Emphasis,
    FootnoteReference,
    HardBreak,
    Image,
    InlineCode,
    InlineMath,
    Link,
    SoftBreak,
    Strikethrough,
    Strong,
    Text,
)
from mddocx.bibliography import BibliographyDatabase, prepare_bibliography
from mddocx.config import FontConfig, RenderConfig
from mddocx.diagnostics import DiagnosticReporter
from mddocx.extensions.base import render_custom_block, render_custom_inline
from mddocx.layout import LayoutPlan, LayoutPlanner
from mddocx.math import DefaultMathConverter
from mddocx.math.preflight import iter_equations
from mddocx.ooxml.charts import ChartEntry, inject_charts
from mddocx.ooxml.comments import append_comment_reference, inject_comments, max_comment_id
from mddocx.ooxml.fields import add_hyperlink, add_internal_hyperlink
from mddocx.ooxml.notes import (
    ENDNOTE,
    FOOTNOTE,
    append_note,
    append_note_reference,
    next_note_id,
    open_note_part,
)
from mddocx.ooxml.numbering import NumberingEngine
from mddocx.ooxml.sequence import get_or_add
from mddocx.ooxml.text import clean_xml_text, configure_xml_run, set_xml_paragraph_rtl
from mddocx.ooxml.utils import paragraph_outline_level
from mddocx.references import ReferenceRegistry, ReferenceTarget
from mddocx.resources import ResourceResolver
from mddocx.scripts import is_rtl_text
from mddocx.styles import (
    FontSlots,
    ensure_styles,
    get_theme,
    validate_style_mapping,
)
from mddocx.styles.default import _mapped_heading_style

from . import (
    charts,
    citations,
    code_blocks,
    data_tables,
    document_setup,
    figures,
    front_matter,
    lists,
    math_blocks,
    tables,
    text_blocks,
)
from .context import RenderContext
from .math_renderer import NativeMathRenderer

_DEFAULT_FONT_FALLBACK = FontConfig().fallback


class DocxRenderer:
    def __init__(self, reporter: DiagnosticReporter | None = None):
        self.reporter = reporter or DiagnosticReporter()
        self.document = None
        self.config = None
        self.numbering = None
        self.resolver = None
        self.math = None
        self._bookmark_id = 1
        self._bookmark_names: set[str] = set()
        self._theme = None
        self._footnote_definitions: dict[str, list] = {}
        self._footnote_ids: dict[str, int] = {}
        self._footnote_entries: dict[int, list] = {}
        self._note_part = None
        self._note_spec = FOOTNOTE
        self._next_note_id = 1
        self._note_width = 0
        self._task_control_id = 1000
        self.references = None
        self._caption_counts: dict[str, int] = {}
        self._caption_section = 0
        self._section_counter_initialized = False
        self._cross_reference_results: list[tuple[Run, ReferenceTarget, str | None]] = []
        self.bibliography = BibliographyDatabase()
        self._cited_keys: list[str] = []
        self._bibliography_rendered = False
        self._comment_entries: dict[int, str] = {}
        self._comment_id = 0
        self._heading_num_id: int | None = None
        self._chart_entries: list[ChartEntry] = []
        self._table_section_restorations = []
        self._layout_plan = LayoutPlan()
        self._paragraph_styles: dict[str, str | None] = {}
        self._heading_styles: dict[tuple[str, str], str] = {}
        self._template_font_styles: dict[str | None, bool] = {}
        self.context: RenderContext | None = None
        self._math_renderer: NativeMathRenderer | None = None

    def render(
        self,
        document: Document,
        config: RenderConfig | None = None,
        layout_plan: LayoutPlan | None = None,
    ) -> bytes:
        self.config = config or RenderConfig()
        self._layout_plan = layout_plan or LayoutPlanner(self.config).plan(document)
        self._theme = get_theme(self.config.theme)
        self.fonts = FontSlots.resolve(self.config, self._theme)
        self.document = document_setup.open_document(self)
        self._bookmark_names.clear()
        self._template_bookmarks = ReferenceRegistry()
        self._template_bookmarks._bookmark_names = self._bookmark_names
        self.references = None
        self._bookmark_id = 1
        self._caption_counts.clear()
        self._caption_section = 0
        self._section_counter_initialized = False
        self._cross_reference_results.clear()
        if self.config.template:
            document_setup.reserve_template_bookmarks(self)
        self._paragraph_styles.clear()
        self._heading_styles.clear()
        self._template_font_styles.clear()
        validate_style_mapping(self.document, self.config, self.reporter)
        ensure_styles(self.document, self.config)
        document_setup.configure_document(self)
        self.numbering = NumberingEngine(
            self.document,
            self.config.lists,
            body_font=(self.config.fonts.body or self._theme.body_font),
        )
        self.resolver = ResourceResolver(
            Path(self.config.base_dir or "."), self.config.resources, self.config.images
        )
        self.math = DefaultMathConverter(cache=self.config.performance.cache_math)
        equations = iter_equations(document) if not self.config.extensions else []
        self._footnote_definitions = dict(getattr(document, "footnotes", {}) or {})
        self._footnote_ids = {}
        self._footnote_entries = {}
        self._note_part = None
        self._note_spec = ENDNOTE if self.config.notes.style == "endnote" else FOOTNOTE
        self.references = ReferenceRegistry.from_document(
            document,
            self._plain_inline_text,
            self.config.references.equation_number_format,
            self.config.references.caption_number_format,
            self.config.references.listing_numbering,
            reserved_bookmarks=self._bookmark_names,
            image_captions_from_title=self.config.image_captions_from_title,
            mermaid_enabled=self.config.mermaid.enabled,
        )
        self.context = RenderContext(
            word_document=self.document,
            config=self.config,
            reporter=self.reporter,
            math=self.math,
            numbering=self.numbering,
            references=self.references,
            resolver=self.resolver,
        )
        self._math_renderer = NativeMathRenderer(self.context)
        (
            self.bibliography,
            self._citation_style,
            self._cited_keys,
            self._citation_bookmarks,
            self._has_bibliography,
        ) = prepare_bibliography(document, self.config, self.references)
        for diagnostic in self.bibliography.diagnostics:
            code, _, message = diagnostic.partition(" ")
            self.reporter.warn(code, message or diagnostic)
        self._bibliography_rendered = False
        self._comment_entries = {}
        self._comment_id = max_comment_id(self.document)
        self._chart_entries = []
        self._table_section_restorations.clear()
        self._heading_num_id = (
            self.numbering.create_heading_scheme(
                self.config.heading_numbering.max_level,
                self.config.heading_numbering.separator,
                self.config.heading_numbering.suffix,
            )
            if self.config.heading_numbering.enabled
            else None
        )
        try:
            self.math.prepare_batch(equations)
            if self.config.title_page.enabled:
                front_matter.render_title_page(self)
            if self.config.abstract.text or self.config.abstract.keywords:
                front_matter.render_abstract(self)
            if self.config.toc.enabled:
                front_matter.render_toc(self)
            for node in document.children:
                self._render_block(node)
            if self._note_part is not None:
                self._render_notes()
            if (
                self.config.citations.auto_bibliography
                and self._cited_keys
                and not self._bibliography_rendered
            ):
                citations.render_bibliography(self)
            tables.remove_empty_table_sections(self)
            citations.refresh_cross_reference_results(self)
            document_setup.request_field_updates(self)
            stream = BytesIO()
            self.document.save(stream)
            blob = stream.getvalue()
            if self._comment_entries and self.config.native_comments.enabled:
                blob = inject_comments(
                    blob,
                    self._comment_entries,
                    author=self.config.native_comments.author,
                    initials=self.config.native_comments.initials,
                )
            if self._chart_entries:
                blob = inject_charts(blob, self._chart_entries)
            from mddocx.ooxml.bangla import apply_bangla_font

            return apply_bangla_font(
                blob, self.config.fonts.bengali, report=self._report_bangla_font
            )
        finally:
            self.resolver.close()

    def _report_bangla_font(self, message: str) -> None:
        self.reporter.warn(
            "FONT301",
            message,
            remediation=(
                "Install the configured Bangla font, or use --bengali-font auto to let "
                "mddocx choose an installed Unicode Bangla font."
            ),
        )

    def _style(self, canonical: str) -> str:
        return _mapped_heading_style(self.document, self.config, canonical, self._heading_styles)

    def _paragraph_style_id(self, canonical: str) -> str | None:
        if self.config.extensions:
            # Extensions can change the style mapping or modify the live Word styles.
            return self.document.part.get_style_id(self._style(canonical), WD_STYLE_TYPE.PARAGRAPH)
        if canonical not in self._paragraph_styles:
            self._paragraph_styles[canonical] = self.document.part.get_style_id(
                self._style(canonical), WD_STYLE_TYPE.PARAGRAPH
            )
        return self._paragraph_styles[canonical]

    def _add_paragraph(self, style: str):
        paragraph = self.document.add_paragraph()
        paragraph._p.style = self._paragraph_style_id(style)
        return paragraph

    def _add_heading(self, level: int):
        paragraph = self._add_paragraph(f"MD Heading {level}")
        if paragraph_outline_level(paragraph) != level - 1:
            # A mapped visual style must retain the Markdown heading's Word hierarchy.
            get_or_add(paragraph._p.get_or_add_pPr(), "w:outlineLvl").set(
                qn("w:val"), str(level - 1)
            )
        return paragraph

    def _apply_planned_paragraph_layout(self, paragraph, node) -> None:
        decision = self._layout_plan.for_node(node)
        if decision is None:
            return
        properties = paragraph._p.get_or_add_pPr()
        get_or_add(properties, "w:keepNext").val = decision.keep_with_next
        get_or_add(properties, "w:keepLines").val = decision.keep_together
        get_or_add(properties, "w:pageBreakBefore").val = decision.page_break_before

    def _render_block(self, node, list_level=0, *, paragraph_style="MD Normal"):
        """Dispatch one block node to the surface module that owns it."""
        if render_custom_block(self.config.extensions, self, node):
            return
        if isinstance(node, Heading):
            text_blocks.render_heading(self, node)
        elif isinstance(node, Paragraph):
            text_blocks.render_paragraph(self, node, style=paragraph_style)
        elif isinstance(node, Callout):
            text_blocks.render_callout(self, node)
        elif isinstance(node, BlockQuote):
            text_blocks.render_block_quote(self, node)
        elif isinstance(node, CodeBlock):
            code_blocks.render_code_block(self, node)
        elif isinstance(node, MathBlock):
            math_blocks.render_math_block(self, node)
        elif isinstance(node, (BulletList, OrderedList)):
            lists.render_list(self, node, list_level)
        elif isinstance(node, Table):
            tables.render_table_block(self, node)
        elif isinstance(node, ImageBlock):
            figures.render_image_block(self, node)
        elif isinstance(node, ChartBlock):
            charts.render_chart(self, node)
        elif isinstance(node, DataTableBlock):
            data_tables.render_data_table(self, node)
        elif isinstance(node, BibliographyBlock):
            citations.render_bibliography(self)
        elif isinstance(node, DefinitionList):
            text_blocks.render_definition_list(self, node)
        elif isinstance(node, HorizontalRule):
            text_blocks.render_horizontal_rule(self)
        elif isinstance(node, PageBreak):
            text_blocks.render_page_break(self)
        elif isinstance(node, SectionBreak):
            text_blocks.render_section_break(self, node)
        else:
            source = getattr(node, "source", None)
            self.reporter.warn(
                "EXT301",
                f"No renderer registered for AST node {type(node).__name__}.",
                getattr(source, "file", None),
                getattr(source, "line", None),
            )

    def _render_notes(self) -> None:
        self._note_width = min(
            section.page_width - section.left_margin - section.right_margin
            for section in self.document.sections
        )
        for note_id, nodes in self._footnote_entries.items():
            paragraph = append_note(self._note_part, note_id, self._note_spec)
            self._configure_run(paragraph.add_run(" "), " ")
            self._render_inlines(paragraph, nodes, in_note=True)
            self._apply_text_direction(paragraph._p, self._plain_inline_text(nodes))

    def _render_inlines(
        self,
        paragraph,
        nodes,
        bold=False,
        italic=False,
        strike=False,
        *,
        inherit_style=False,
        in_note=False,
        in_link=False,
    ):
        inherit_emphasis = inherit_style or in_note or self._inherits_template_style(paragraph._p)
        for node in nodes:
            state = {"bold": bold, "italic": italic, "strike": strike}
            if not in_note and render_custom_inline(
                self.config.extensions, self, paragraph, node, state
            ):
                continue
            if isinstance(node, (Text, InlineCode)):
                code = isinstance(node, InlineCode)
                text = clean_xml_text(node.code if code else node.text)
                r = paragraph.add_run(text)
                if bold or not inherit_emphasis:
                    r.bold = bold
                if italic or not inherit_emphasis:
                    r.italic = italic
                if strike or not inherit_emphasis:
                    r.font.strike = strike
                self._configure_run(r, text, code=code, inherit_style=inherit_style)
            elif isinstance(node, Strong):
                self._render_inlines(
                    paragraph,
                    node.children,
                    True,
                    italic,
                    strike,
                    inherit_style=inherit_style,
                    in_note=in_note,
                    in_link=in_link,
                )
            elif isinstance(node, Emphasis):
                self._render_inlines(
                    paragraph,
                    node.children,
                    bold,
                    True,
                    strike,
                    inherit_style=inherit_style,
                    in_note=in_note,
                    in_link=in_link,
                )
            elif isinstance(node, Strikethrough):
                self._render_inlines(
                    paragraph,
                    node.children,
                    bold,
                    italic,
                    True,
                    inherit_style=inherit_style,
                    in_note=in_note,
                    in_link=in_link,
                )
            elif isinstance(node, Link):
                self._render_link(
                    paragraph,
                    node,
                    bold,
                    italic,
                    strike,
                    inherit_style,
                    in_note=in_note,
                    in_link=in_link,
                )
            elif isinstance(node, CrossReference):
                citations.render_cross_reference(self, paragraph, node)
            elif isinstance(node, Citation):
                for key in node.keys:
                    if key not in self.bibliography.entries:
                        self.reporter.warn(
                            "CITE201",
                            f"Unresolved citation key: {key}",
                            getattr(node.source, "file", None),
                            getattr(node.source, "line", None),
                        )
                text = self.bibliography.cite(node.keys, self._citation_style, node.suffix)
                if (
                    getattr(self.config.citations, "hyperlink_citations", True)
                    and self._has_bibliography
                    and len(node.keys) == 1
                    and node.keys[0] in self.bibliography.entries
                ):
                    add_internal_hyperlink(
                        paragraph,
                        clean_xml_text(text),
                        self._citation_bookmarks[node.keys[0]],
                    )
                else:
                    r = paragraph.add_run(clean_xml_text(text))
                    self._configure_run(r, text, inherit_style=inherit_style)
            elif isinstance(node, InlineMath):
                self._append_math(paragraph, node.source_text, False, node.source)
            elif isinstance(node, FootnoteReference):
                if in_note:
                    marker = f"[^{node.label}]"
                    self._configure_run(paragraph.add_run(marker), marker)
                    continue
                definition = self._footnote_definitions.get(node.label)
                if definition is None:
                    self.reporter.warn(
                        "FOOTNOTE201",
                        f"Undefined footnote reference: {node.label}",
                        getattr(node.source, "file", None),
                        getattr(node.source, "line", None),
                    )
                    r = paragraph.add_run(f"[^{node.label}]")
                    self._configure_run(r, r.text, inherit_style=inherit_style)
                else:
                    footnote_id = self._footnote_ids.get(node.label)
                    if footnote_id is None:
                        if self._note_part is None:
                            self._note_part = open_note_part(self.document.part, self._note_spec)
                            self._next_note_id = next_note_id(self._note_part, self._note_spec)
                        footnote_id = self._next_note_id
                        self._next_note_id += 1
                        self._footnote_ids[node.label] = footnote_id
                        self._footnote_entries[footnote_id] = definition
                    append_note_reference(paragraph, footnote_id, self._note_spec)
            elif isinstance(node, Comment):
                if not in_note and self.config.native_comments.enabled:
                    self._comment_id += 1
                    self._comment_entries[self._comment_id] = node.text
                    append_comment_reference(paragraph, self._comment_id)
            elif isinstance(node, SoftBreak):
                paragraph.add_run(" ")
            elif isinstance(node, HardBreak):
                paragraph.add_run().add_break()
            elif isinstance(node, Image):
                figures.add_image(
                    self,
                    paragraph,
                    node.src,
                    node.alt,
                    title=node.title,
                    source=node.source,
                    link_fallback=not in_link,
                )

    def _render_link(
        self,
        paragraph,
        node: Link,
        bold,
        italic,
        strike,
        inherit_style,
        *,
        in_note=False,
        in_link=False,
    ) -> None:
        internal = node.href.startswith("#") and self.references is not None
        link = None
        if internal:
            target = self.references.get(node.href[1:])
            if target is not None:
                link = add_internal_hyperlink(paragraph, None, target.bookmark)
            else:
                self.reporter.warn(
                    "REF201",
                    f"Unresolved internal link: {node.href}",
                    getattr(node.source, "file", None),
                    getattr(node.source, "line", None),
                )
        else:
            link = add_hyperlink(paragraph, None, node.href)
        if link is not None and node.title:
            link.set(qn("w:tooltip"), clean_xml_text(node.title))
        offset = len(paragraph._p)
        self._render_inlines(
            paragraph,
            node.children,
            bold,
            italic,
            strike,
            inherit_style=inherit_style,
            in_note=in_note,
            in_link=in_link or link is not None,
        )
        if link is not None:
            children = list(paragraph._p)[offset:]
            for child in children:
                for run in child.iter(qn("w:r")):
                    properties = get_or_add(run, "w:rPr")
                    get_or_add(properties, "w:color").set(qn("w:val"), "0563C1")
                    get_or_add(properties, "w:u").set(qn("w:val"), "single")
            link.extend(children)

    def _plain_inline_text(self, nodes) -> str:
        out = []
        for n in nodes:
            if isinstance(n, Text):
                out.append(n.text)
            elif isinstance(n, InlineCode):
                out.append(n.code)
            elif isinstance(n, InlineMath):
                out.append(n.source_text)
            elif isinstance(n, Image):
                out.append(n.alt)
            elif isinstance(n, Comment):
                pass
            elif isinstance(n, (SoftBreak, HardBreak)):
                out.append(" ")
            elif hasattr(n, "children"):
                out.append(self._plain_inline_text(n.children))
        return "".join(out)

    def _append_math(self, paragraph, latex: str, display: bool, source=None):
        if self._math_renderer is None:
            raise RuntimeError("Math renderer is unavailable before render context initialization.")
        self._math_renderer.append(paragraph, latex, display=display, source=source)

    def _rtl_for_text(self, text: str) -> bool:
        if self.config.rtl == "force":
            return True
        if self.config.rtl == "off":
            return False
        return is_rtl_text(text)

    def _configure_run(
        self, run, text: str, code: bool = False, *, inherit_style: bool = False
    ) -> None:
        """Configure a python-docx run with the document's script font slots."""
        self._configure_xml_run(run._r, text, code=code, inherit_style=inherit_style)

    def _inherits_template_style(self, paragraph_element) -> bool:
        if not self.config.template:
            return False
        if self.config.preserve_template_styles:
            return True
        if not self.config.style_map.mapping:
            return False
        style_id = paragraph_element.style
        if not self.config.extensions and style_id in self._template_font_styles:
            return self._template_font_styles[style_id]
        mapped = set(self.config.style_map.mapping.values())
        style = self.document.styles.get_by_id(style_id, WD_STYLE_TYPE.PARAGRAPH)
        seen = set()
        inherited = False
        while style is not None and style.style_id not in seen:
            if style.name in mapped:
                inherited = True
                break
            seen.add(style.style_id)
            style = style.base_style
        if not self.config.extensions:
            self._template_font_styles[style_id] = inherited
        return inherited

    def _configure_xml_run(
        self, run, text: str, code: bool = False, *, inherit_style: bool = False
    ) -> None:
        """Configure any raw ``w:r`` element, including note and header runs.

        Bound as the note-part callback, so it accepts ``(run, text)``.
        """
        if not text:
            return
        rtl = self._rtl_for_text(text)
        body = None if inherit_style and not code else self.fonts.for_text(rtl=rtl, code=code)
        east_asia, complex_script = self.fonts.east_asia, self.fonts.complex_script
        if self.config.template:
            paragraph = next(run.iterancestors(qn("w:p")), None)
            if paragraph is not None and self._inherits_template_style(paragraph):
                if not code and not self.config.fonts.body:
                    body = None
                elif (
                    code
                    and not self.config.fonts.code
                    and paragraph.style == self._paragraph_style_id("MD Code")
                ):
                    body = None
                explicit_fallback = self.config.fonts.fallback != _DEFAULT_FONT_FALLBACK
                if not self.config.fonts.east_asia and not explicit_fallback:
                    east_asia = None
                if not self.config.fonts.complex_script and not explicit_fallback:
                    complex_script = None
        configure_xml_run(
            run,
            text,
            body,
            east_asia,
            complex_script,
            rtl,
        )

    def _apply_text_direction(self, paragraph_element, text: str) -> None:
        """Apply bidi direction and reading-start alignment to a ``w:p`` element."""
        if not text or not self._rtl_for_text(text):
            return
        set_xml_paragraph_rtl(paragraph_element, True)
        ppr = paragraph_element.find(qn("w:pPr"))
        if ppr is not None and ppr.find(qn("w:jc")) is None:
            justify = OxmlElement("w:jc")
            # Word mirrors paragraph justification under bidi: left is the RTL start.
            justify.set(qn("w:val"), "left")
            ppr.append(justify)

    def _apply_text_policy(
        self, paragraph, text: str | None = None, *, inherit_style: bool = False
    ) -> None:
        """Apply script fonts and direction to a paragraph built outside block rendering."""
        if text is None:
            text = "".join(node.text or "" for node in paragraph._p.iter(qn("w:t")))
        for run in paragraph._p.iter(qn("w:r")):
            run_text = "".join(node.text or "" for node in run.iter(qn("w:t")))
            self._configure_xml_run(run, run_text, inherit_style=inherit_style)
        self._apply_text_direction(paragraph._p, text)
