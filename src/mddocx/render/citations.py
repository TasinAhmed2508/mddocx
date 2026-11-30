"""Reference surfaces: caption labels/fields, cross-references, and bibliography.

All three read the shared ``ReferenceRegistry`` and emit Word fields, so they own
the numbered-reference presentation rather than the surrounding block structure.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from docx.shared import Mm

from mddocx.ast.inline import CrossReference
from mddocx.ooxml.fields import (
    add_bookmark,
    add_chapter_seq_field,
    add_hyperlink,
    add_ref_field,
    add_seq_field,
)
from mddocx.ooxml.text import clean_xml_text

from . import text_blocks

if TYPE_CHECKING:
    from mddocx.render.renderer import DocxRenderer


def display_label(renderer: DocxRenderer, kind: str) -> str:
    return {
        "Figure": renderer.config.references.figure_label,
        "Table": renderer.config.references.table_label,
        "Equation": renderer.config.references.equation_label,
        "Listing": renderer.config.references.listing_label,
    }.get(kind, kind)


def render_caption(
    renderer: DocxRenderer,
    label: str,
    caption: str,
    identifier: str | None,
    *,
    keep_with_next: bool = True,
) -> None:
    if renderer.config.references.caption_number_format == "section" and (
        label != "Listing" or renderer.config.references.listing_numbering
    ):
        text_blocks.initialize_section_counter(renderer)
    p = renderer._add_paragraph("MD Caption")
    p.paragraph_format.keep_together = True
    p.paragraph_format.keep_with_next = keep_with_next
    target = renderer.references.get(identifier) if identifier and renderer.references else None
    if label == "Listing" and not renderer.config.references.listing_numbering:
        p.add_run(clean_xml_text(caption))
        renderer._apply_text_policy(p, caption)
        if target:
            add_bookmark(p, target.bookmark, renderer._bookmark_id)
            renderer._bookmark_id += 1
        return
    p.add_run(display_label(renderer, label) + " ")
    count = renderer._caption_counts.get(label, 0) + 1
    renderer._caption_counts[label] = count
    number: int | str = count
    if renderer.config.references.caption_number_format == "section":
        number = f"{max(1, renderer._caption_section)}.{count}"
        add_chapter_seq_field(
            p,
            label,
            str(max(1, renderer._caption_section)),
            str(count),
            target.bookmark if target else None,
            renderer._bookmark_id if target else None,
        )
    else:
        add_seq_field(
            p,
            label,
            str(count),
            target.bookmark if target else None,
            renderer._bookmark_id if target else None,
        )
    if target:
        target.number = number
        renderer._bookmark_id += 1
    if caption:
        p.add_run(" — " + clean_xml_text(caption))
        renderer._apply_text_policy(p, caption)
    else:
        renderer._apply_text_policy(p, label)


def render_cross_reference(renderer: DocxRenderer, paragraph, node: CrossReference) -> None:
    target = renderer.references.get(node.target) if renderer.references else None
    if not target:
        text = (node.prefix + " " if node.prefix else "") + "@" + node.target
        r = paragraph.add_run(text)
        renderer._configure_run(r, text)
        renderer.reporter.warn(
            "REF202",
            f"Unresolved cross-reference: {node.target}",
            getattr(node.source, "file", None),
            getattr(node.source, "line", None),
        )
        return
    prefix = node.prefix
    if not renderer.config.references.enabled:
        if (
            prefix is None
            and renderer.config.references.include_prefix_in_crossrefs
            and target.kind != "Section"
        ):
            prefix = display_label(renderer, target.kind)
        if target.number is None:
            value = target.title or node.target
            if prefix and value.lower().startswith(prefix.lower()):
                prefix = None
        else:
            value = str(target.number or "?")
        text = ((prefix + " ") if prefix else "") + value
        r = paragraph.add_run(text)
        renderer._configure_run(r, text)
        renderer._cross_reference_results.append((r, target, prefix))
        return
    if (
        prefix is None
        and renderer.config.references.include_prefix_in_crossrefs
        and target.kind != "Section"
    ):
        prefix = display_label(renderer, target.kind)
    if (
        target.kind == "Section"
        and prefix
        and (target.title or "").lower().startswith(prefix.lower())
    ):
        prefix = None
    if prefix:
        r = paragraph.add_run(prefix + " ")
        renderer._configure_run(r, r.text)
    value = target.title or node.target if target.number is None else str(target.number)
    result = add_ref_field(paragraph, target.bookmark, value)
    if result is not None:
        renderer._cross_reference_results.append((result, target, None))


def refresh_cross_reference_results(renderer: DocxRenderer) -> None:
    # Forward references and recovered blocks can change the final caption number.
    for run, target, prefix in renderer._cross_reference_results:
        value = (
            str(target.number) if target.number is not None else target.title or target.identifier
        )
        if prefix and target.number is None and value.lower().startswith(prefix.lower()):
            prefix = None
        run.text = (prefix + " " if prefix else "") + value


def render_bibliography(renderer: DocxRenderer) -> None:
    if renderer._bibliography_rendered:
        return
    renderer._bibliography_rendered = True
    title = clean_xml_text(renderer.config.citations.bibliography_title)
    last = renderer.document.paragraphs[-1] if renderer.document.paragraphs else None
    has_explicit_heading = bool(
        last
        and (last._p.getnext() is None or last._p.getnext().tag.endswith("}sectPr"))
        and last.text.strip().casefold() == title.strip().casefold()
        and last.style is not None
        and (last.style.name or "").startswith(("MD Heading", "Heading"))
    )
    if not has_explicit_heading:
        p = renderer._add_paragraph("MD Heading 1")
        p.add_run(title)
        renderer._apply_text_policy(p, title, inherit_style=True)
    cited = set(renderer._cited_keys)
    include_all = getattr(renderer.config.citations, "bibliography_include", "cited") == "all"
    keys = None if include_all or not cited else renderer._cited_keys
    entries = renderer.bibliography.formatted_segments(renderer._citation_style, keys)
    for key, segments in entries:
        bp = renderer._add_paragraph("MD Normal")
        bp.paragraph_format.left_indent = Mm(6)
        bp.paragraph_format.first_line_indent = Mm(-6)
        for segment in segments:
            text = clean_xml_text(segment.text)
            if segment.href and getattr(renderer.config.citations, "hyperlink_doi_and_url", True):
                add_hyperlink(
                    bp,
                    text,
                    segment.href,
                    font_name=renderer.fonts.for_text(rtl=renderer._rtl_for_text(text)),
                    rtl=renderer._rtl_for_text(text),
                )
            else:
                run = bp.add_run(text)
                renderer._configure_run(run, text)
        renderer._apply_text_policy(bp, " ".join(segment.text for segment in segments))
        name = renderer._citation_bookmarks[key]
        if name not in renderer._bookmark_names:
            renderer._bookmark_names.add(name)
            add_bookmark(bp, name, renderer._bookmark_id)
            renderer._bookmark_id += 1
