from __future__ import annotations

import re
from typing import TYPE_CHECKING

from lxml import etree, html

from mddocx.ast.base import SourcePosition, iter_nodes
from mddocx.ast.block import Paragraph, Table, TableCell, TableRow
from mddocx.ast.inline import (
    Emphasis,
    HardBreak,
    Image,
    InlineCode,
    InlineMath,
    Link,
    Strikethrough,
    Strong,
    Text,
)
from mddocx.diagnostics import MddocxError
from mddocx.table_grid import table_grid

from .compatibility import MathSyntaxIssue, split_cell_math

if TYPE_CHECKING:
    from markdown_it.token import Token

    from .markdown import MarkdownParser

_FORMATTING = {
    "strong": Strong,
    "b": Strong,
    "em": Emphasis,
    "i": Emphasis,
    "s": Strikethrough,
    "del": Strikethrough,
}


def parse_html_table(parser: MarkdownParser, token: Token) -> Table | Paragraph:
    source = parser._pos(token)
    math_issues: list[MathSyntaxIssue] = []

    def position(element) -> SourcePosition:
        return SourcePosition(source.file, (source.line or 1) + (element.sourceline or 1) - 1, 1)

    def text_nodes(value: str, pos: SourcePosition, math: bool) -> list:
        parts = split_cell_math(value, pos.line or 1, math_issues) if math else [("text", value)]
        return [
            InlineMath(source_text=text, source=pos)
            if kind == "math"
            else Text(text=re.sub(r"\s+", " ", text), source=pos)
            for kind, text in parts
        ]

    def trim_space(nodes: list, *, trailing: bool) -> None:
        index = -1 if trailing else 0
        while nodes:
            node = nodes[index]
            if isinstance(node, Text):
                node.text = node.text.rstrip() if trailing else node.text.lstrip()
                if node.text:
                    break
            elif isinstance(node, (Strong, Emphasis, Strikethrough, Link)):
                trim_space(node.children, trailing=trailing)
                if node.children:
                    break
            else:
                break
            nodes.pop(index)

    def paragraph_edge(element, *, leading: bool) -> bool:
        if leading and (element.text or "").strip():
            return False
        for child in element if leading else reversed(element):
            if not leading and (child.tail or "").strip():
                return False
            if child.tag == "p":
                return True
            if (
                child.text_content().strip()
                or child.tag in {"img", "br", "code"}
                or child.find(".//img") is not None
                or child.find(".//br") is not None
                or child.find(".//code") is not None
                or (leading and (child.tail or "").strip())
            ):
                return False
        return False

    def inlines(element, *, trim: bool = False, math: bool = True) -> list:
        pos = position(element)
        nodes = text_nodes(element.text, pos, math) if element.text else []
        boundary = None
        boundary_index = 0

        def extend(values: list) -> None:
            if nodes and nodes[-1] is boundary:
                trim_space(values, trailing=False)
            nodes.extend(values)

        def paragraph_boundary() -> None:
            nonlocal boundary, boundary_index
            trim_space(nodes, trailing=True)
            if nodes and (
                boundary is None
                or any(
                    not isinstance(node, (HardBreak, Strong, Emphasis, Strikethrough, Link))
                    for node in iter_nodes(nodes[boundary_index + 1 :])
                )
            ):
                boundary = HardBreak(source=pos)
                boundary_index = len(nodes)
                nodes.append(boundary)

        for child in element:
            if (child.tag in _FORMATTING or child.tag == "span") and child.find(".//p") is not None:
                raise ValueError("Paragraphs nested inside inline elements are unsupported.")
            if child.tag in _FORMATTING:
                extend([_FORMATTING[child.tag](children=inlines(child, math=math), source=pos)])
            elif child.tag == "br":
                extend([HardBreak(source=pos)])
            elif child.tag == "img" and (src := child.get("src", "").strip()):
                extend(
                    [
                        Image(
                            src=src,
                            alt=child.get("alt", ""),
                            title=child.get("title"),
                            source=position(child),
                        )
                    ]
                )
            elif child.tag == "code" and not len(child):
                extend([InlineCode(code=child.text or "", source=pos)])
            elif child.tag == "a":
                href = child.get("href", "")
                if not href or not parser.md.validateLink(href):
                    raise ValueError("Unsupported hyperlink destination.")
                if paragraph_edge(child, leading=True):
                    paragraph_boundary()
                extend(
                    [
                        Link(
                            href=parser.md.normalizeLink(href),
                            title=child.get("title"),
                            children=inlines(child, math=False),
                            source=pos,
                        )
                    ]
                )
                if paragraph_edge(child, leading=False):
                    paragraph_boundary()
            elif child.tag in {"span", "p"}:
                if child.tag == "p":
                    paragraph_boundary()
                extend(inlines(child, math=math))
                if child.tag == "p":
                    paragraph_boundary()
            else:
                raise ValueError("Unsupported element inside a table cell.")
            if child.tail:
                extend(text_nodes(child.tail, position(child), math))
        if nodes and nodes[-1] is boundary:
            nodes.pop()
        if trim:
            trim_space(nodes, trailing=False)
            trim_space(nodes, trailing=True)
        return nodes

    try:
        if not re.search(r"</table\s*>\s*$", token.content, re.I):
            raise ValueError("Missing closing table tag.")
        root = html.fragment_fromstring(
            token.content,
            parser=html.HTMLParser(no_network=True, recover=False, remove_comments=True),
        )
        if root.tag != "table" or root.find(".//table") is not None:
            raise ValueError("Nested or invalid HTML table.")
        for element in root.iter():
            if element.tag in {"table", "thead", "tbody", "tfoot", "tr", "colgroup", "col"} and (
                (element.text or "").strip() or any((child.tail or "").strip() for child in element)
            ):
                raise ValueError("Text outside table cells or captions would be lost.")
        groups: list[tuple[str, list]] = []
        caption = None
        for group in root:
            if group.tag == "caption" and caption is None:
                if group.find(".//img") is not None:
                    raise ValueError("Unsupported image inside a table caption.")
                inlines(group, math=False)
                caption = " ".join(group.text_content().split())
                continue
            if group.tag == "colgroup" and all(col.tag == "col" for col in group):
                continue
            if group.tag not in {"thead", "tbody", "tfoot", "tr"}:
                raise ValueError("Unsupported HTML table structure.")
            if group.tag == "tr" and groups and groups[-1][0] == "tr":
                groups[-1][1].append(group)
            else:
                groups.append((group.tag, [group] if group.tag == "tr" else list(group)))
        # HTML places headers first and defers footer groups until the body has been laid out.
        group_order = {"thead": 0, "tbody": 1, "tr": 1, "tfoot": 2}
        rows = []
        for kind, group_rows in sorted(groups, key=lambda item: group_order[item[0]]):
            for index, row in enumerate(group_rows):
                if row.tag != "tr" or any(cell.tag not in {"td", "th"} for cell in row):
                    raise ValueError("Expected HTML table rows and cells.")
                cells = []
                remaining = len(group_rows) - index
                for cell in row:
                    rowspan = int(cell.get("rowspan", "1"))
                    if rowspan > remaining:
                        raise ValueError("HTML row span extends beyond its row group.")
                    align = cell.get("align", "").lower()
                    css = re.search(
                        r"(?:^|;)\s*text-align\s*:\s*(left|center|right)\s*(?:;|$)",
                        cell.get("style", ""),
                        re.I,
                    )
                    if css:
                        align = css[1].lower()
                    cells.append(
                        TableCell(
                            children=parser._image_only_fragment(inlines(cell, trim=True)),
                            alignment=align if align in {"left", "center", "right"} else None,
                            header=cell.tag == "th",
                            source=position(cell),
                            row_span=rowspan or remaining,
                            column_span=int(cell.get("colspan", "1")),
                        )
                    )
                header = kind == "thead" or (
                    kind != "tfoot" and bool(cells and all(cell.header for cell in cells))
                )
                rows.append(TableRow(cells=cells, header=header, source=position(row)))
        if not rows or not any(row.cells for row in rows):
            raise ValueError("HTML table is empty.")
        table = Table(rows=rows, caption=caption, source=source)
        table_grid(table, parser.max_table_cells)
        parser.math_syntax_issues.extend(math_issues)
        return table
    except MddocxError as exc:
        if exc.diagnostic.code != "TABLE402":
            raise
        message = exc.diagnostic.message
    except (ValueError, etree.LxmlError) as exc:
        message = str(exc)
    parser.reporter.warn(
        "TABLE202",
        "HTML table kept as source text. " + message,
        source.file,
        source.line,
        "Use a complete table with rectangular rows and supported cell elements.",
    )
    return Paragraph(children=[Text(text=token.content, source=source)], source=source)
