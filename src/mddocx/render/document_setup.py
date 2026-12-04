"""Document shell: opening the package, core properties, and field updates."""

from __future__ import annotations

from typing import TYPE_CHECKING

from docx import Document as WordDocument
from docx.opc.constants import CONTENT_TYPE as CT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn

from mddocx.templates import load_template
from mddocx.ooxml.text import clean_xml_text

from . import sections

_BOOKMARK_STORIES = {
    CT.WML_DOCUMENT_MAIN,
    CT.WML_HEADER,
    CT.WML_FOOTER,
    CT.WML_FOOTNOTES,
    CT.WML_ENDNOTES,
    CT.WML_COMMENTS,
}

if TYPE_CHECKING:
    from mddocx.render.renderer import DocxRenderer


def open_document(renderer: DocxRenderer):
    if renderer.config.template is None:
        return WordDocument()
    return load_template(renderer.config.template, renderer.config.validation)


def configure_document(renderer: DocxRenderer) -> None:
    preserve_page = bool(renderer.config.template and renderer.config.preserve_template_page_setup)
    for section in renderer.document.sections:
        sections.configure_section(renderer, section, preserve_page=preserve_page)
    props = renderer.document.core_properties
    if renderer.config.title:
        props.title = clean_xml_text(renderer.config.title)
    if renderer.config.author:
        props.author = clean_xml_text(renderer.config.author)
    if renderer.config.subject:
        props.subject = clean_xml_text(renderer.config.subject)
    if renderer.config.keywords:
        props.keywords = clean_xml_text(renderer.config.keywords)
    if renderer.config.comments:
        props.comments = clean_xml_text(renderer.config.comments)
    if renderer.config.created_at:
        props.created = renderer.config.created_at


def reserve_template_bookmarks(renderer: DocxRenderer) -> None:
    for part in renderer.document.part.package.parts:
        if part.content_type not in _BOOKMARK_STORIES:
            continue
        root = getattr(part, "element", None)
        if root is None:
            root = parse_xml(part.blob)
        for node in root.iter(qn("w:bookmarkStart"), qn("w:bookmarkEnd")):
            name = node.get(qn("w:name"))
            if name:
                renderer._bookmark_names.add(name)
            try:
                renderer._bookmark_id = max(
                    renderer._bookmark_id, int(node.get(qn("w:id"), "0")) + 1
                )
            except ValueError:
                continue


def request_field_updates(renderer: DocxRenderer) -> None:
    if not renderer.config.fields.update_on_open:
        return
    settings = renderer.document.settings.element
    node = settings.find(qn("w:updateFields"))
    if node is None:
        node = OxmlElement("w:updateFields")
        settings.append(node)
    node.set(qn("w:val"), "true")
