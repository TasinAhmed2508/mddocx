from __future__ import annotations

from pathlib import Path, PurePosixPath
import re
from html import unescape
from urllib.parse import unquote, urlsplit
from markdown_it import MarkdownIt
from markdown_it.token import Token

from mddocx.ast.base import Document, SourcePosition, iter_nodes
from mddocx.ast.block import (
    BlockQuote,
    BulletList,
    CodeBlock,
    Heading,
    HorizontalRule,
    ImageBlock,
    ListItem,
    MathBlock,
    OrderedList,
    PageBreak,
    Paragraph,
    SectionBreak,
    Table,
    TableCell,
    TableRow,
    ChartBlock,
    DataTableBlock,
    BibliographyBlock,
    DefinitionList,
    DefinitionItem,
    Callout,
)
from mddocx.ast.inline import (
    Emphasis,
    HardBreak,
    Image,
    InlineCode,
    InlineMath,
    Link,
    SoftBreak,
    Strikethrough,
    Strong,
    Text,
    FootnoteReference,
    CrossReference,
    Citation,
    Comment,
    link_content,
)
from .compatibility import (
    MathSyntaxIssue,
    display_math_block,
    is_math_fence,
    math_aware_fence,
    definition_list_block,
    semantic_container_block,
    normalize_export_citations,
    extract_footnote_definitions,
    protect_escaped_footnote_references,
    restore_inline_math_text,
    shield_inline_math,
    shield_inline_tokens,
    split_footnote_references,
    split_text_math,
    split_comment_markup,
)
from .frontmatter import split_front_matter
from mddocx.attributes import parse_attribute_list, parse_line_spec
from mddocx.extensions.base import call_configure_markdown, parse_custom_block, parse_custom_inline
from mddocx.diagnostics import Diagnostic, DiagnosticReporter, MddocxError
from mddocx.recovery import recovery_block
from mddocx.config import MetadataConfig
from mddocx.metadata import sanitize_markdown_metadata

_IMAGE_LINK_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".svg", ".webp"}


class MarkdownParser:
    _HTML_IMG_RE = re.compile(r"^\s*<img\b(?P<attrs>[^>]*)/?>\s*$", re.I | re.S)
    _HTML_ANCHOR_RE = re.compile(r"^<a\b(?P<attrs>[^>]*)>$", re.I | re.S)
    _HTML_ATTR_RE = re.compile(
        r"(?P<name>[A-Za-z_:][\w:.-]*)\s*=\s*(?P<quote>['\"])(?P<value>.*?)(?P=quote)",
        re.S,
    )

    @classmethod
    def _html_image(cls, value: str) -> Image | None:
        """Recognize a standalone safe HTML ``img`` element.

        Markdown exported by browsers and office tools commonly uses ``<img>``
        for data-URI figures.  Raw HTML remains non-executable; only the image's
        inert attributes are translated to the same AST node as Markdown image
        syntax so the normal bounded resource resolver still validates it.
        """
        match = cls._HTML_IMG_RE.match(value)
        if not match:
            return None
        attrs = cls._html_attributes(match.group("attrs"))
        src = attrs.get("src", "").strip()
        if not src:
            return None
        return Image(src=src, alt=attrs.get("alt", ""), title=attrs.get("title"))

    @classmethod
    def _html_attributes(cls, value: str) -> dict[str, str]:
        return {
            item.group("name").lower(): unescape(item.group("value"))
            for item in cls._HTML_ATTR_RE.finditer(value)
        }

    def _html_image_link(self, tokens: list[Token], start: int) -> tuple[Link, int] | None:
        match = self._HTML_ANCHOR_RE.fullmatch(tokens[start].content)
        if match is None:
            return None
        attributes = self._html_attributes(match.group("attrs"))
        href = self.md.normalizeLink(attributes.get("href", "").strip())
        if not href or not self.md.validateLink(href):
            return None
        has_image = False
        for end in range(start + 1, len(tokens)):
            token = tokens[end]
            if token.type in {"link_open", "link_close"}:
                break
            if token.type != "html_inline":
                continue
            if re.fullmatch(r"</a\s*>", token.content, re.I):
                if has_image:
                    children, _ = self._inline_range(tokens[start + 1 : end], 0, None)
                    return Link(
                        href=href, title=attributes.get("title"), children=children
                    ), end + 1
                break
            if self._html_image(token.content) is None:
                break
            has_image = True
        return None

    def _html_image_link_block(self, token: Token) -> Paragraph | None:
        text = token.content.strip()
        if not re.match(r"<a\b", text, re.I):
            return None
        children: list[Token] = []
        self.md.inline.parse(text, self.md, self._parse_env, children)
        linked = self._html_image_link(children, 0) if children else None
        if linked is None or linked[1] != len(children):
            return None
        source = self._pos(token)
        link = linked[0]
        self._attach_inline_source([link], source)
        return Paragraph(children=[link], source=source)

    def _html_image_blocks(self, token: Token) -> list:
        """Keep inert mixed HTML text and images in their authored order."""
        from lxml import etree, html
        from markdown_it.common.html_re import HTML_TAG_RE

        source = self._pos(token)
        blocks: list = []
        pending: list = []
        formatting = {
            "b": Strong,
            "strong": Strong,
            "i": Emphasis,
            "em": Emphasis,
            "s": Strikethrough,
            "del": Strikethrough,
        }

        def position(element) -> SourcePosition:
            return SourcePosition(
                source.file, (source.line or 1) + (element.sourceline or 1) - 1, 1
            )

        def trim(nodes: list, *, trailing: bool) -> None:
            index = -1 if trailing else 0
            while nodes:
                node = nodes[index]
                if isinstance(node, Text):
                    node.text = node.text.rstrip() if trailing else node.text.lstrip()
                    if node.text:
                        break
                elif isinstance(node, (Strong, Emphasis, Strikethrough, Link)):
                    trim(node.children, trailing=trailing)
                    if node.children:
                        break
                else:
                    break
                nodes.pop(index)

        def flush() -> None:
            trim(pending, trailing=False)
            trim(pending, trailing=True)
            if pending:
                blocks.append(Paragraph(children=list(pending), source=pending[0].source))
                pending.clear()

        def append(node, wrappers) -> None:
            for cls, attributes in reversed(wrappers):
                node = cls(children=[node], **attributes)
            pending.append(node)

        def text(value: str | None, element, wrappers) -> None:
            if value:
                append(Text(text=re.sub(r"\s+", " ", value), source=position(element)), wrappers)

        def visit(element, wrappers=()) -> None:
            text(element.text, element, wrappers)
            for child in element:
                tag, pos = child.tag, position(child)
                if tag in {"div", "p", "figure", "figcaption"}:
                    flush()
                    visit(child, wrappers)
                    flush()
                elif tag in formatting:
                    visit(child, (*wrappers, (formatting[tag], {"source": pos})))
                elif tag == "span":
                    visit(child, wrappers)
                elif tag == "a":
                    href = child.get("href", "").strip()
                    if not href or not self.md.validateLink(href):
                        raise ValueError("Unsupported hyperlink destination.")
                    visit(
                        child,
                        (
                            *wrappers,
                            (
                                Link,
                                {
                                    "href": self.md.normalizeLink(href),
                                    "title": child.get("title"),
                                    "source": pos,
                                },
                            ),
                        ),
                    )
                elif tag == "img" and (src := child.get("src", "").strip()):
                    append(
                        Image(
                            src=src, alt=child.get("alt", ""), title=child.get("title"), source=pos
                        ),
                        wrappers,
                    )
                elif tag == "br":
                    append(HardBreak(source=pos), wrappers)
                elif tag == "code" and not len(child):
                    append(InlineCode(code=child.text or "", source=pos), wrappers)
                else:
                    raise ValueError("Unsupported element inside an HTML image fragment.")
                text(child.tail, child, wrappers)

        try:
            # A blank line can split the existing disclosure wrapper across HTML blocks.
            fragment = re.sub(r"(?im)^[ \t]*</details>[ \t]*$", "", token.content)
            # Recovery parsers can discard unfinished attributes without logging an error.
            # Keep tolerant unquoted URLs, including query '=' characters.
            complete_tag = re.compile(r"""<(?:[^<>"']|"[^"]*"|'[^']*')*>""")
            consumed = 0
            for opening in re.finditer(r"<(?=[A-Za-z/!?])", fragment):
                if opening.start() < consumed:
                    continue
                tag = HTML_TAG_RE.match(fragment, opening.start()) or complete_tag.match(
                    fragment, opening.start()
                )
                if tag is None:
                    raise ValueError("Malformed HTML image fragment.")
                consumed = tag.end()
            parser = html.HTMLParser(no_network=True, recover=True, remove_comments=True)
            root = html.fragment_fromstring(
                fragment,
                create_parent="div",
                parser=parser,
            )
            # HTML4 diagnostics also flag HTML5 tags and literal URL query ampersands.
            if any(
                error.type_name not in {"HTML_UNKNOWN_TAG", "ERR_ENTITYREF_SEMICOL_MISSING"}
                for error in parser.error_log
            ):
                raise ValueError("Malformed HTML image fragment.")
            visit(root)
            flush()
        except (ValueError, etree.LxmlError) as exc:
            self.reporter.warn(
                "PARSE355",
                "HTML image fragment kept as source text. " + str(exc),
                source.file,
                source.line,
                "Use p/div/figure/figcaption with supported text, formatting, links and images.",
            )
            return [Paragraph(children=[Text(text=token.content, source=source)], source=source)]
        if all(isinstance(node, Image) for block in blocks for node in block.children):
            return [
                ImageBlock(src=node.src, alt=node.alt, title=node.title, source=node.source)
                for block in blocks
                for node in block.children
            ]
        return blocks

    def __init__(
        self,
        extensions: tuple[object, ...] = (),
        metadata_config: MetadataConfig | None = None,
        *,
        recovery_reporter: DiagnosticReporter | None = None,
        reporter: DiagnosticReporter | None = None,
        max_table_cells: int = 100_000,
    ) -> None:
        self.recovery_reporter = recovery_reporter
        self.reporter = reporter or DiagnosticReporter()
        self.max_table_cells = max_table_cells
        self.extensions = extensions
        self.metadata_config = metadata_config or MetadataConfig()
        self.md = MarkdownIt("commonmark").enable("table").enable("strikethrough")
        from .tables import table_block

        self.md.block.ruler.at("table", table_block, {"alt": ["paragraph", "reference"]})
        self.md.block.ruler.at(
            "fence", math_aware_fence, {"alt": ["paragraph", "reference", "blockquote", "list"]}
        )
        self.md.block.ruler.before(
            "paragraph", "mddocx_display_math", display_math_block, {"alt": ["paragraph"]}
        )
        self.md.block.ruler.before(
            "paragraph", "mddocx_definition", definition_list_block, {"alt": ["paragraph"]}
        )
        self.md.block.ruler.before(
            "paragraph", "mddocx_container", semantic_container_block, {"alt": ["paragraph"]}
        )
        self.md.core.ruler.before("inline", "mddocx_inline_math", shield_inline_tokens)
        call_configure_markdown(self.extensions, self.md)
        self.source_file: str | None = None

    def parse_file(self, path: str | Path) -> Document:
        path = Path(path)
        return self.parse(path.read_text(encoding="utf-8"), source_file=str(path))

    def parse(
        self,
        markdown: str,
        source_file: str | None = None,
        *,
        base_line_offset: int = 0,
        sanitize_metadata: bool = True,
    ) -> Document:
        self.source_file = source_file
        self.math_syntax_issues: list[MathSyntaxIssue] = []
        if sanitize_metadata:
            markdown = sanitize_markdown_metadata(markdown, self.metadata_config).markdown
        metadata, body, line_offset = split_front_matter(markdown, source_file=self.source_file)
        body = normalize_export_citations(body, strip=self.metadata_config.ai_export != "keep")
        body, footnote_sources = extract_footnote_definitions(body)
        body = protect_escaped_footnote_references(body)
        self._line_offset = line_offset + base_line_offset
        self._parse_env = {
            "mddocx_math_issues": self.math_syntax_issues,
            "mddocx_line_offset": self._line_offset,
        }
        tokens = self.md.parse(body, self._parse_env)
        children, _ = self._parse_blocks(tokens, 0, None)
        children = self._postprocess_blocks(children)
        footnotes: dict[str, list] = {}
        for label, (note_source, line) in footnote_sources.items():
            position = SourcePosition(source_file, line + self._line_offset, 1)
            footnotes[label] = self._image_only_fragment(
                self._parse_inline_fragment(
                    protect_escaped_footnote_references(note_source), position
                )
            )
        for issue in sorted(self.math_syntax_issues, key=lambda item: item.line):
            self.reporter.warn(
                "MATH101",
                issue.message,
                source_file,
                issue.line,
                "Close the explicit math delimiter/fence or escape it when literal text is intended.",
            )
        return Document(
            children=children,
            metadata=metadata,
            footnotes=footnotes,
            source=SourcePosition(file=source_file, line=1, column=1),
        )

    def _pos(self, token: Token) -> SourcePosition:
        line = token.map[0] + 1 + getattr(self, "_line_offset", 0) if token.map else None
        return SourcePosition(file=self.source_file, line=line, column=1 if line else None)

    def _parse_blocks(self, tokens: list[Token], i: int, stop: str | None) -> tuple[list, int]:
        nodes: list = []
        while i < len(tokens):
            t = tokens[i]
            if stop and t.type == stop:
                return nodes, i + 1
            custom = parse_custom_block(self.extensions, self, tokens, i)
            if custom is not None:
                custom_node, i = custom
                if custom_node is not None:
                    if isinstance(custom_node, list):
                        nodes.extend(custom_node)
                    else:
                        nodes.append(custom_node)
                continue
            if t.type == "mddocx_callout_open":
                inner, i = self._parse_blocks(tokens, i + 1, "mddocx_callout_close")
                nodes.append(Callout(**t.meta, children=inner, source=self._pos(t)))
            elif t.type == "mddocx_bibliography":
                nodes.append(BibliographyBlock(source=self._pos(t)))
                i += 1
            elif t.type == "mddocx_definition":
                items = []
                for line, term, definition in t.meta["pairs"]:
                    position = SourcePosition(self.source_file, line + 1 + self._line_offset, 1)
                    items.append(
                        DefinitionItem(
                            term=self._parse_inline_fragment(term, position),
                            definition=self._parse_inline_fragment(
                                definition,
                                SourcePosition(self.source_file, line + 2 + self._line_offset, 1),
                            ),
                            source=position,
                        )
                    )
                nodes.append(DefinitionList(items=items, source=self._pos(t)))
                i += 1
            elif t.type == "heading_open":
                level = int(t.tag[1])
                inline = tokens[i + 1]
                heading_children = self._inline(inline.children or [], self._pos(t))
                identifier, _attrs = self._extract_trailing_attrs(heading_children)
                nodes.append(
                    Heading(
                        level=level,
                        children=heading_children,
                        identifier=identifier,
                        source=self._pos(t),
                    )
                )
                i += 3
            elif t.type == "paragraph_open":
                inline = tokens[i + 1]
                source = self._pos(t)
                content = self._inline(inline.children or [], source)
                image = self._standalone_image(content, source)
                nodes.append(
                    image if image is not None else Paragraph(children=content, source=source)
                )
                i += 3
            elif t.type == "mddocx_display_math":
                identifier, attrs = self._parse_attrs_text(t.info)
                nodes.append(
                    MathBlock(
                        source_text=t.content.strip(),
                        identifier=identifier,
                        caption=attrs.get("caption"),
                        source=self._pos(t),
                    )
                )
                i += 1
            elif t.type in {"fence", "code_block"}:
                info = (t.info or "").strip()
                if is_math_fence(info):
                    nodes.append(MathBlock(source_text=t.content.strip(), source=self._pos(t)))
                elif info == "mddocx-bibliography":
                    nodes.append(BibliographyBlock(source=self._pos(t)))
                elif info == "mddocx-definition":
                    items = []
                    position = self._pos(t)
                    for line in t.content.splitlines():
                        if "\t" not in line:
                            continue
                        term, definition = line.split("\t", 1)
                        items.append(
                            DefinitionItem(
                                term=self._parse_inline_fragment(term, position),
                                definition=self._parse_inline_fragment(definition, position),
                                source=position,
                            )
                        )
                    nodes.append(DefinitionList(items=items, source=position))
                else:
                    language, identifier, attrs = self._parse_fence_info(info)
                    kind = (language or "").lower()
                    chart = kind in {"chart", "mddocx-chart"}
                    if chart or kind in {"data-table", "datatable", "mddocx-data-table"}:
                        parse = self._chart_block if chart else self._data_table_block
                        try:
                            node = parse(t, identifier, attrs)
                        except (MddocxError, TypeError, ValueError, OverflowError) as exc:
                            position = self._pos(t)
                            diagnostic = (
                                exc.diagnostic
                                if isinstance(exc, MddocxError)
                                else Diagnostic(
                                    "error",
                                    "PARSE354",
                                    f"Invalid {kind} declaration: {exc}",
                                    position.file,
                                    position.line,
                                )
                            )
                            if self.recovery_reporter is None:
                                if isinstance(exc, MddocxError):
                                    raise
                                raise MddocxError(diagnostic) from exc
                            node = recovery_block(
                                self.recovery_reporter, diagnostic, t.content, position
                            )
                        nodes.append(node)
                    else:
                        code = t.content.rstrip("\n")
                        nodes.append(
                            CodeBlock(
                                code=code,
                                language=language,
                                identifier=identifier,
                                caption=attrs.get("caption"),
                                line_numbers=(
                                    attrs.get("linenos", attrs.get("line_numbers", "")).lower()
                                    in {"1", "true", "yes", "on"}
                                )
                                if ("linenos" in attrs or "line_numbers" in attrs)
                                else None,
                                highlight_lines=parse_line_spec(
                                    attrs.get("highlight") or attrs.get("hl_lines"),
                                    max_line=len(code.splitlines()) or 1,
                                ),
                                show_language_label=(
                                    attrs.get("label", "").lower() in {"1", "true", "yes", "on"}
                                )
                                if "label" in attrs
                                else None,
                                source=self._pos(t),
                            )
                        )
                i += 1
            elif t.type == "blockquote_open":
                inner, i = self._parse_blocks(tokens, i + 1, "blockquote_close")
                callout = self._callout_from_quote(inner, self._pos(t))
                nodes.append(
                    callout
                    if callout is not None
                    else BlockQuote(children=inner, source=self._pos(t))
                )
            elif t.type in {"bullet_list_open", "ordered_list_open"}:
                node, i = self._parse_list(tokens, i)
                nodes.append(node)
            elif t.type == "table_open":
                node, i = self._parse_table(tokens, i)
                nodes.append(node)
            elif t.type == "mddocx_table":
                nodes.append(self._compatible_table(t))
                i += 1
            elif t.type == "mddocx_html_table" or (
                t.type == "html_block" and re.match(r"\s*<table(?:\s|>)", t.content, re.I)
            ):
                from .html_table import parse_html_table

                nodes.append(parse_html_table(self, t))
                i += 1
            elif t.type == "hr":
                nodes.append(HorizontalRule(source=self._pos(t)))
                i += 1
            elif t.type in {"html_block", "html_inline"}:
                directive = t.content.strip().lower()
                if directive == "<!-- pagebreak -->":
                    nodes.append(PageBreak(source=self._pos(t)))
                elif section := re.fullmatch(
                    r"<!--\s*sectionbreak(?:\s+orientation=(portrait|landscape))?\s*-->", directive
                ):
                    nodes.append(SectionBreak(orientation=section[1], source=self._pos(t)))
                elif t.type == "html_block" and (linked := self._html_image_link_block(t)):
                    nodes.append(linked)
                elif re.search(r"<img\b", t.content, re.I):
                    nodes.extend(self._html_image_blocks(t))
                elif directive in {"<details>", "</details>"}:
                    # Disclosure containers have no Word equivalent. Their
                    # contents still render normally instead of becoming a
                    # multi-megabyte literal HTML paragraph.
                    pass
                elif directive.startswith("<summary>") and directive.endswith("</summary>"):
                    summary = re.sub(r"^\s*<summary>|</summary>\s*$", "", t.content, flags=re.I)
                    nodes.append(
                        Paragraph(children=[Text(text=unescape(summary))], source=self._pos(t))
                    )
                else:
                    # Raw HTML execution/rendering is intentionally unsupported.
                    # Preserve authored source visibly instead of silently dropping it.
                    nodes.append(Paragraph(children=[Text(text=t.content)], source=self._pos(t)))
                i += 1
            else:
                i += 1
        return nodes, i

    def _chart_block(self, t: Token, identifier: str | None, attrs: dict[str, str]) -> ChartBlock:
        spec = self._parse_yaml_mapping(t.content, "chart", t)
        series = spec.get("series") or []
        if isinstance(series, dict):
            series = [{"name": str(k), "values": v} for k, v in series.items()]
        if not isinstance(series, list):
            raise MddocxError(
                Diagnostic(
                    "error",
                    "PARSE351",
                    "Chart 'series' must be a list or mapping.",
                    self.source_file,
                    getattr(self._pos(t), "line", None),
                )
            )
        raw_fields = spec.get("series_fields") or spec.get("values") or []
        if isinstance(raw_fields, str):
            raw_fields = [raw_fields]
        categories = spec.get("categories") or []
        if not isinstance(categories, list):
            categories = []
        x_axis = spec.get("x_axis")
        y_axis = spec.get("y_axis")
        secondary_axis = spec.get("secondary_axis")
        if not isinstance(x_axis, dict):
            x_axis = {}
        if not isinstance(y_axis, dict):
            y_axis = {}
        if not isinstance(secondary_axis, dict):
            secondary_axis = {}
        raw_secondary = spec.get("secondary_series") or []
        if isinstance(raw_secondary, str):
            raw_secondary = [raw_secondary]
        legend = spec.get("legend", "right")
        if isinstance(legend, bool):
            legend = "right" if legend else "none"
        return ChartBlock(
            chart_type=str(spec.get("type") or "column"),
            title=str(spec.get("title") or ""),
            categories=list(categories),
            series=list(series),
            source_path=str(spec.get("source")) if spec.get("source") else None,
            category_field=str(spec.get("category") or spec.get("x"))
            if (spec.get("category") or spec.get("x"))
            else None,
            series_fields=tuple(str(v) for v in raw_fields),
            identifier=identifier or (str(spec.get("id")) if spec.get("id") else None),
            caption=attrs.get("caption")
            or (str(spec.get("caption")) if spec.get("caption") else None),
            width_mm=float(spec["width_mm"]) if spec.get("width_mm") is not None else None,
            height_mm=float(spec["height_mm"]) if spec.get("height_mm") is not None else None,
            x_axis_title=str(x_axis.get("title")) if x_axis.get("title") is not None else None,
            y_axis_title=str(y_axis.get("title")) if y_axis.get("title") is not None else None,
            x_min=float(x_axis["min"]) if x_axis.get("min") is not None else None,
            x_max=float(x_axis["max"]) if x_axis.get("max") is not None else None,
            y_min=float(y_axis["min"]) if y_axis.get("min") is not None else None,
            y_max=float(y_axis["max"]) if y_axis.get("max") is not None else None,
            x_number_format=str(x_axis.get("number_format"))
            if x_axis.get("number_format") is not None
            else None,
            y_number_format=str(y_axis.get("number_format"))
            if y_axis.get("number_format") is not None
            else None,
            legend_position=str(legend).lower(),
            data_labels=bool(spec.get("data_labels", False)),
            show_gridlines=bool(spec.get("gridlines", True)),
            secondary_series=tuple(str(v) for v in raw_secondary),
            secondary_axis_title=str(secondary_axis.get("title"))
            if secondary_axis.get("title") is not None
            else None,
            secondary_min=float(secondary_axis["min"])
            if secondary_axis.get("min") is not None
            else None,
            secondary_max=float(secondary_axis["max"])
            if secondary_axis.get("max") is not None
            else None,
            secondary_number_format=str(secondary_axis.get("number_format"))
            if secondary_axis.get("number_format") is not None
            else None,
            style=int(spec["style"]) if spec.get("style") is not None else None,
            source=self._pos(t),
        )

    def _data_table_block(
        self, t: Token, identifier: str | None, attrs: dict[str, str]
    ) -> DataTableBlock:
        spec = self._parse_yaml_mapping(t.content, "data table", t)
        raw_columns = spec.get("columns") or []
        if isinstance(raw_columns, str):
            raw_columns = [raw_columns]
        if not spec.get("source"):
            raise MddocxError(
                Diagnostic(
                    "error",
                    "PARSE352",
                    "Data table requires a source path.",
                    self.source_file,
                    getattr(self._pos(t), "line", None),
                )
            )
        return DataTableBlock(
            source_path=str(spec["source"]),
            columns=tuple(str(v) for v in raw_columns),
            identifier=identifier or (str(spec.get("id")) if spec.get("id") else None),
            caption=attrs.get("caption")
            or (str(spec.get("caption")) if spec.get("caption") else None),
            source=self._pos(t),
        )

    def _parse_yaml_mapping(self, text: str, label: str, token: Token) -> dict:
        try:
            import yaml  # type: ignore

            value = yaml.safe_load(text) if text.strip() else {}
        except Exception as exc:
            raise MddocxError(
                Diagnostic(
                    "error",
                    "PARSE350",
                    f"Unable to parse {label} YAML: {type(exc).__name__}",
                    self.source_file,
                    getattr(self._pos(token), "line", None),
                )
            ) from exc
        if value is None:
            return {}
        if not isinstance(value, dict):
            raise MddocxError(
                Diagnostic(
                    "error",
                    "PARSE350",
                    f"{label.title()} block must contain a YAML mapping.",
                    self.source_file,
                    getattr(self._pos(token), "line", None),
                )
            )
        return value

    @staticmethod
    def _callout_from_quote(children: list, source) -> Callout | None:
        if not children or not isinstance(children[0], Paragraph):
            return None
        paragraph = children[0]
        if not paragraph.children or not isinstance(paragraph.children[0], Text):
            return None
        first = paragraph.children[0]
        match = re.match(
            r"^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION|EXAMPLE)\](?:[ \t]+(.*))?$",
            first.text.strip(),
            re.I,
        )
        if not match:
            return None
        kind = match.group(1).lower()
        title = (match.group(2) or "").strip() or None
        paragraph.children.pop(0)
        if not paragraph.children:
            children = children[1:]
        return Callout(kind=kind, title=title, children=children, source=source)

    def _parse_list(self, tokens: list[Token], i: int):
        opener = tokens[i]
        ordered = opener.type == "ordered_list_open"
        close = "ordered_list_close" if ordered else "bullet_list_close"
        start = int(opener.attrGet("start") or 1) if ordered else 1
        items: list[ListItem] = []
        i += 1
        while i < len(tokens) and tokens[i].type != close:
            if tokens[i].type == "list_item_open":
                pos = self._pos(tokens[i])
                children, i = self._parse_blocks(tokens, i + 1, "list_item_close")
                task_checked = self._extract_task_state(children)
                items.append(ListItem(children=children, task_checked=task_checked, source=pos))
            else:
                i += 1
        i += 1  # list close
        if ordered:
            return OrderedList(items=items, start=start, source=self._pos(opener)), i
        return BulletList(items=items, source=self._pos(opener)), i

    @staticmethod
    def _extract_task_state(children: list) -> bool | None:
        """Recognize GitHub/Pandoc task-list markers without altering normal list text.

        Detection happens at the AST boundary so renderers can emit a native Word
        checkbox instead of baking ``[x]`` into text. Only a marker at the start
        of the first paragraph of a list item is recognized.
        """
        if not children or not isinstance(children[0], Paragraph):
            return None
        paragraph = children[0]
        if not paragraph.children or not isinstance(paragraph.children[0], Text):
            return None
        first = paragraph.children[0]
        match = re.match(r"^\[(?P<state>[ xX])\](?:[ \t]+|$)", first.text)
        if not match:
            return None
        first.text = first.text[match.end() :]
        return match.group("state").lower() == "x"

    _ATTR_RE = re.compile(r"\{(?P<body>[^{}]+)\}\s*$")

    @staticmethod
    def _parse_attrs_text(text: str) -> tuple[str | None, dict[str, str]]:
        parsed = parse_attribute_list(text)
        values = dict(parsed.values)
        if parsed.classes:
            values["class"] = " ".join(parsed.classes)
        return parsed.identifier, values

    def _extract_trailing_attrs(self, children: list) -> tuple[str | None, dict[str, str]]:
        if not children or not isinstance(children[-1], Text):
            return None, {}
        m = self._ATTR_RE.search(children[-1].text)
        if not m:
            return None, {}
        identifier, attrs = self._parse_attrs_text("{" + m.group("body") + "}")
        children[-1].text = children[-1].text[: m.start()].rstrip()
        if not children[-1].text:
            children.pop()
        return identifier, attrs

    def _parse_fence_info(self, info: str) -> tuple[str | None, str | None, dict[str, str]]:
        if not info:
            return None, None, {}
        m = re.match(r"^(\S+?)(?:\s+(\{.*\}))?$", info.strip())
        if not m:
            return info.strip() or None, None, {}
        language = m.group(1) or None
        identifier, attrs = self._parse_attrs_text(m.group(2) or "")
        return language, identifier, attrs

    def _postprocess_blocks(self, nodes: list) -> list:
        out: list = []
        for node in nodes:
            if isinstance(node, (BlockQuote, Callout)):
                node.children = self._postprocess_blocks(node.children)
            elif isinstance(node, (BulletList, OrderedList)):
                for item in node.items:
                    item.children = self._postprocess_blocks(item.children)
            if isinstance(node, Paragraph):
                text = self._plain_text(node.children).strip()
                identifier, attrs = self._parse_attrs_text(text)
                if (
                    (identifier or attrs)
                    and out
                    and isinstance(
                        out[-1],
                        (MathBlock, Table, ImageBlock, CodeBlock, ChartBlock, DataTableBlock),
                    )
                ):
                    target = out[-1]
                    if identifier:
                        target.identifier = identifier
                    if attrs.get("caption"):
                        target.caption = attrs["caption"]
                    if isinstance(target, ImageBlock):
                        width = attrs.get("width")
                        if width and width.endswith("%"):
                            try:
                                target.width_percent = float(width[:-1])
                            except ValueError:
                                pass
                        target.align = attrs.get("align") or target.align
                        if "decorative" in attrs:
                            target.decorative = attrs["decorative"].lower() in {"1", "true", "yes"}
                    continue
                cap = re.match(
                    r"^(Figure|Table|Equation|Listing)\s*:\s*(.+?)(?:\s+(\{.*\}))?$", text, re.I
                )
                if (
                    cap
                    and out
                    and isinstance(
                        out[-1],
                        (MathBlock, Table, ImageBlock, CodeBlock, ChartBlock, DataTableBlock),
                    )
                ):
                    target = out[-1]
                    target.caption = cap.group(2).strip()
                    if cap.group(3):
                        ident, more = self._parse_attrs_text(cap.group(3))
                        if ident:
                            target.identifier = ident
                        if more.get("caption"):
                            target.caption = more["caption"]
                    continue
            out.append(node)
        return out

    @staticmethod
    def _plain_text(nodes: list) -> str:
        parts: list[str] = []
        for node in nodes:
            if isinstance(node, Text):
                parts.append(node.text)
            elif hasattr(node, "children"):
                parts.append(MarkdownParser._plain_text(node.children))
        return "".join(parts)

    def _standalone_image(self, content: list, source: SourcePosition) -> ImageBlock | None:
        if not content:
            return None
        first = content[0]
        tail = content[1:]
        if not all(isinstance(node, Text) for node in tail):
            return None
        if isinstance(first, Text):
            if tail or not first.text.lstrip().startswith(("http://", "https://")):
                return None
            url, *attribute_text = first.text.split(maxsplit=1)
            image = self._linked_image(Text(text=url))
            tail = [Text(text=text) for text in attribute_text]
        else:
            image = first if isinstance(first, Image) else self._linked_image(first)
            # Prose links keep their original text when they are not promoted to figures.
            if tail and isinstance(first, Link):
                tail[-1] = Text(text=tail[-1].text)
        if image is None:
            return None
        identifier, attrs = self._extract_trailing_attrs(tail)
        if any(node.text.strip() for node in tail):
            return None
        width = attrs.get("width", "")
        return ImageBlock(
            src=image.src,
            alt=image.alt,
            title=image.title,
            identifier=identifier,
            caption=attrs.get("caption"),
            width_percent=(
                float(width[:-1])
                if width.endswith("%") and width[:-1].replace(".", "", 1).isdigit()
                else None
            ),
            align=attrs.get("align"),
            decorative=attrs.get("decorative", "false").lower() in {"1", "true", "yes"},
            source=source,
        )

    @staticmethod
    def _linked_image(node) -> Image | None:
        if isinstance(node, Link):
            url = node.href
        elif isinstance(node, Text):
            url = node.text.strip()
            if not url.startswith(("http://", "https://")) or any(c.isspace() for c in url):
                return None
        else:
            return None
        try:
            parsed = urlsplit(url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                return None
        except ValueError:
            return None
        if PurePosixPath(unquote(parsed.path)).suffix.lower() not in _IMAGE_LINK_SUFFIXES:
            return None
        alt, title = "", None
        if isinstance(node, Link):
            # A label can contain styling, while a linked picture keeps its own click target.
            if any(
                not isinstance(
                    child,
                    (
                        Text,
                        InlineCode,
                        InlineMath,
                        Emphasis,
                        Strong,
                        Strikethrough,
                        SoftBreak,
                        HardBreak,
                    ),
                )
                for child in iter_nodes(node.children)
            ):
                return None
            alt = "".join(value for value in link_content(node.children) if isinstance(value, str))
            title = node.title
        return Image(src=url, alt=alt if alt != url else "", title=title, source=node.source)

    def _image_only_fragment(self, nodes: list) -> list:
        """Embed an image link that occupies a table cell or note by itself."""
        content = (
            nodes
            if len(nodes) < 2
            else [node for node in nodes if not isinstance(node, Text) or node.text.strip()]
        )
        if len(content) != 1 or (image := self._linked_image(content[0])) is None:
            return nodes
        original = content[0]
        return [
            Link(
                href=image.src,
                title=image.title,
                children=[image],
                source=original.source,
            )
        ]

    @staticmethod
    def _image_description(token: Token) -> str:
        if token.children is None:
            return restore_inline_math_text(token.content)
        parts = []
        for child in token.children:
            if child.type in {"text", "text_special"}:
                text = restore_inline_math_text(child.content)
                parts.extend(
                    f"[^{value}]" if kind == "footnote" else value
                    for kind, value in split_footnote_references(text)
                )
            elif child.type == "code_inline":
                parts.append(child.content)
            elif child.type == "image":
                parts.append(MarkdownParser._image_description(child))
            elif child.type in {"softbreak", "hardbreak"} or (
                child.type == "html_inline" and re.fullmatch(r"<br\s*/?>", child.content, re.I)
            ):
                parts.append(" ")
        return "".join(parts)

    _COMBINED_REF_RE = re.compile(
        r"\[(?P<prefix>Figure|Table|Equation|Listing|Section)\s+@(?P<target>[A-Za-z0-9_.:-]+)\]",
        re.I,
    )

    def _split_refs_and_citations(self, text: str) -> list:
        nodes: list = []
        pos = 0
        combined: dict[str, tuple[str, str]] = {}

        def repl(match):
            key = f"MDDOCXREF{len(combined)}TOKEN"
            combined[key] = (match.group("prefix"), match.group("target"))
            return key

        text = self._COMBINED_REF_RE.sub(repl, text)
        pattern = re.compile(
            r"MDDOCXREF\d+TOKEN|\[@[^\]]+\]|(?<![\w@])@(?:fig|tbl|eq|lst|sec)-[A-Za-z0-9_.:-]+"
        )
        for match in pattern.finditer(text):
            if match.start() > pos:
                nodes.append(Text(text=text[pos : match.start()]))
            token = match.group(0)
            if token in combined:
                prefix, target = combined[token]
                nodes.append(CrossReference(target=target, prefix=prefix.title()))
            elif token.startswith("[@"):
                content = token[2:-1].strip()
                parts = [p.strip() for p in content.split(";") if p.strip()]
                keys: list[str] = []
                suffixes: list[str] = []
                for part in parts:
                    if part.startswith("@"):
                        part = part[1:]
                    key, _, suffix = part.partition(",")
                    keys.append(key.strip())
                    if suffix.strip():
                        suffixes.append(suffix.strip())
                nodes.append(Citation(keys=keys, suffix="; ".join(suffixes) or None))
            else:
                raw_target = token[1:]
                target = raw_target.rstrip(".,;:!?")
                trailing = raw_target[len(target) :]
                nodes.append(CrossReference(target=target, prefix=None))
                if trailing:
                    nodes.append(Text(text=trailing))
            pos = match.end()
        if pos < len(text):
            nodes.append(Text(text=text[pos:]))
        return nodes

    def _compatible_table(self, token: Token) -> Table:
        from mddocx.table_grid import WORD_COLUMNS

        rows = token.meta["rows"]
        alignments = token.meta["alignments"]
        width = max(len(cells) for _, cells in rows)
        source = self._pos(token)
        if width > WORD_COLUMNS or len(rows) * width > self.max_table_cells:
            code = "TABLE401" if width > WORD_COLUMNS else "LIMIT404"
            raise MddocxError(
                Diagnostic(
                    "error",
                    code,
                    "Table exceeds the Word column or configured cell limit. Split the table.",
                    source.file,
                    source.line,
                )
            )
        result = []
        for index, (line, cells) in enumerate(rows):
            position = SourcePosition(self.source_file, line + 1 + self._line_offset, 1)
            if len(cells) > len(alignments):
                self.reporter.warn(
                    "TABLE201",
                    "Table widened to preserve extra cells.",
                    position.file,
                    position.line,
                    "Add headers and delimiter cells for the extra columns.",
                )
            contents = []
            for column in range(width):
                contents.append(
                    TableCell(
                        children=(
                            self._image_only_fragment(
                                self._parse_inline_fragment(cells[column], position)
                            )
                            if column < len(cells)
                            else []
                        ),
                        alignment=alignments[column] if column < len(alignments) else None,
                        header=index == 0,
                        source=position,
                    )
                )
            result.append(TableRow(cells=contents, header=index == 0, source=position))
        return Table(rows=result, source=source)

    def _parse_table(self, tokens: list[Token], i: int):
        opener = tokens[i]
        rows: list[TableRow] = []
        header_section = False
        current_cells: list[TableCell] | None = None
        i += 1
        while i < len(tokens) and tokens[i].type != "table_close":
            t = tokens[i]
            if t.type == "thead_open":
                header_section = True
            elif t.type == "thead_close":
                header_section = False
            elif t.type == "tr_open":
                current_cells = []
            elif t.type in {"th_open", "td_open"}:
                is_header = t.type == "th_open" or header_section
                align = None
                style = t.attrGet("style") or ""
                if "text-align:" in style:
                    align = style.split("text-align:", 1)[1].split(";", 1)[0].strip()
                inline = (
                    tokens[i + 1]
                    if i + 1 < len(tokens) and tokens[i + 1].type == "inline"
                    else None
                )
                cell_children = self._inline(inline.children or [], self._pos(t)) if inline else []
                if current_cells is not None:
                    current_cells.append(
                        TableCell(
                            children=self._image_only_fragment(cell_children),
                            alignment=align,
                            header=is_header,
                            source=self._pos(t),
                        )
                    )
            elif t.type == "tr_close" and current_cells is not None:
                rows.append(
                    TableRow(
                        cells=current_cells,
                        header=header_section or all(c.header for c in current_cells),
                        source=self._pos(t),
                    )
                )
                current_cells = None
            i += 1
        return Table(rows=rows, source=self._pos(opener)), i + 1

    def _parse_inline_fragment(self, text: str, position: SourcePosition) -> list:
        text = shield_inline_math(
            text, start_line=position.line or 1, issues=self.math_syntax_issues
        )
        tokens = self.md.parseInline(text, self._parse_env)
        return self._inline(tokens[0].children or [], position) if tokens else []

    def _inline(self, tokens: list[Token], source: SourcePosition | None = None) -> list:
        nodes, _ = self._inline_range(tokens, 0, None)
        if source is not None:
            self._attach_inline_source(nodes, source)
        return nodes

    def _attach_inline_source(self, nodes: list, source: SourcePosition) -> None:
        for node in nodes:
            if getattr(node, "source", None) is None:
                node.source = source
            children = getattr(node, "children", None)
            if isinstance(children, list):
                self._attach_inline_source(children, source)

    def _inline_range(self, tokens: list[Token], i: int, stop: str | None):
        nodes: list = []
        while i < len(tokens):
            t = tokens[i]
            if stop and t.type == stop:
                return nodes, i + 1
            custom = parse_custom_inline(self.extensions, self, tokens, i)
            if custom is not None:
                custom_node, i = custom
                if custom_node is not None:
                    if isinstance(custom_node, list):
                        nodes.extend(custom_node)
                    else:
                        nodes.append(custom_node)
                continue
            if t.type == "text":
                for kind, value in split_text_math(t.content):
                    if kind == "math":
                        nodes.append(InlineMath(source_text=value))
                    else:
                        for comment_kind, comment_value in split_comment_markup(value):
                            if comment_kind == "comment":
                                nodes.append(Comment(text=comment_value))
                                continue
                            for subkind, subvalue in split_footnote_references(comment_value):
                                if subkind == "footnote":
                                    nodes.append(FootnoteReference(label=subvalue))
                                else:
                                    nodes.extend(self._split_refs_and_citations(subvalue))
                i += 1
            elif t.type == "code_inline":
                nodes.append(InlineCode(code=t.content))
                i += 1
            elif t.type == "softbreak":
                nodes.append(SoftBreak())
                i += 1
            elif t.type == "hardbreak":
                nodes.append(HardBreak())
                i += 1
            elif t.type in {"strong_open", "em_open", "s_open", "link_open"}:
                close = {
                    "strong_open": "strong_close",
                    "em_open": "em_close",
                    "s_open": "s_close",
                    "link_open": "link_close",
                }[t.type]
                inner, i = self._inline_range(tokens, i + 1, close)
                if t.type == "strong_open":
                    nodes.append(Strong(children=inner))
                elif t.type == "em_open":
                    nodes.append(Emphasis(children=inner))
                elif t.type == "s_open":
                    nodes.append(Strikethrough(children=inner))
                else:
                    nodes.append(
                        Link(href=t.attrGet("href") or "", title=t.attrGet("title"), children=inner)
                    )
            elif t.type == "image":
                alt = self._image_description(t)
                nodes.append(Image(src=t.attrGet("src") or "", alt=alt, title=t.attrGet("title")))
                i += 1
            elif t.type == "html_inline":
                if linked := self._html_image_link(tokens, i):
                    link, i = linked
                    nodes.append(link)
                    continue
                if re.fullmatch(r"<br\s*/?>", t.content, flags=re.I):
                    nodes.append(HardBreak())
                else:
                    image = self._html_image(t.content)
                    nodes.append(image if image is not None else Text(text=t.content))
                i += 1
            else:
                i += 1
        return nodes, i
