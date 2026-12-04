"""Read retained template inputs without rendering or serializing a document."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import posixpath
from pathlib import Path

from docx.oxml.ns import qn
from docx.shared import Mm
from lxml import etree

from .config import Margins, RenderConfig
from .config_validation import validate_page_margins
from .ooxml.sections import ensure_section_geometry
from .ooxml.package import relationship_target
from .references import ReferenceRegistry
from .styles.default import _mapped_heading_style, resolve_style_name

BODY = "word/document.xml"
_STORIES = {
    qn(f"w:{name}") for name in ("document", "hdr", "ftr", "footnotes", "endnotes", "comments")
}


@dataclass(frozen=True)
class TemplateSnapshot:
    roots: dict[str, etree._Element]
    assets: dict[str, str]
    pages: tuple[tuple[int, ...], ...]
    source_file: str | None
    heading_ref_style: str
    style_roles: dict[str, str]
    ambiguous_roles: tuple[str, ...]
    explicit_final_section: bool

    @classmethod
    def read(cls, document, config: RenderConfig) -> TemplateSnapshot:
        heading_ref_style = (
            _mapped_heading_style(document, config, "MD Heading 1", {})
            if config.header.section_title
            else "MD Heading 1"
        )
        roots = {}
        assets = {}
        parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
        for part in document.part.package.parts:
            name = str(part.partname).lstrip("/")
            if name.endswith(".xml"):
                element = getattr(part, "element", None)
                roots[name] = (
                    element if element is not None else etree.fromstring(part.blob, parser)
                )
            else:
                assets[name] = sha256(part.blob).hexdigest()
            if part.rels:
                folder, leaf = posixpath.split(name)
                roots[posixpath.join(folder, "_rels", leaf + ".rels")] = etree.fromstring(
                    part.rels.xml, parser
                )
        pages = []
        for section in document.sections:
            ensure_section_geometry(section)
            if config.template is not None and config.preserve_template_page_setup:
                width, height = section.page_width.twips, section.page_height.twips
                margins = tuple(
                    getattr(section, name).twips
                    for name in ("top_margin", "bottom_margin", "left_margin", "right_margin")
                )
                validate_page_margins(
                    width,
                    height,
                    Margins(**dict(zip(("top", "bottom", "left", "right"), margins, strict=True))),
                )
            else:
                width, height = (
                    (Mm(210).twips, Mm(297).twips)
                    if config.page.size == "A4"
                    else (Mm(215.9).twips, Mm(279.4).twips)
                )
                if config.page.orientation == "landscape":
                    width, height = height, width
                margins = tuple(
                    Mm(getattr(config.page.margins, name)).twips
                    for name in ("top", "bottom", "left", "right")
                )
            pages.append((width, height, *margins))
        roles = {}
        ambiguous = set()
        for canonical in ("MD Normal", "MD Title", "MD Subtitle", "MD Caption"):
            target = resolve_style_name(document, config, canonical)
            ident = document.styles[target].style_id
            if ident in roles:
                ambiguous.add(ident)
            roles[ident] = canonical.replace(" ", "")
        return cls(
            roots,
            assets,
            tuple(pages),
            str(Path(config.template).expanduser().resolve())
            if config.template is not None
            else None,
            heading_ref_style,
            {ident: role for ident, role in roles.items() if ident not in ambiguous},
            tuple(sorted(ambiguous)),
            roots[BODY].find(f"{qn('w:body')}/{qn('w:sectPr')}") is not None,
        )

    def reserved_bookmarks(self, config: RenderConfig) -> set[str]:
        registry = ReferenceRegistry()
        registry._bookmark_names.update(
            node.get(qn("w:name"))
            for root in self.roots.values()
            if root.tag in _STORIES
            for node in root.iter(qn("w:bookmarkStart"))
            if node.get(qn("w:name"))
        )
        previous: dict[tuple[str, str], tuple[str, ...]] = {}
        for section in self.roots[BODY].iter(qn("w:sectPr")):
            for kind in ("header", "footer"):
                for variant in ("default", "first", "even"):
                    reference = next(
                        (
                            node
                            for node in section.findall(qn(f"w:{kind}Reference"))
                            if node.get(qn("w:type")) == variant
                        ),
                        None,
                    )
                    key = kind, variant
                    names = previous.get(key, ())
                    if reference is not None:
                        part = relationship_target(self.roots, BODY, reference.get(qn("r:id")))
                        root = self.roots.get(part)
                        names = (
                            tuple(
                                node.get(qn("w:name"), "copy")
                                for node in root.iter(qn("w:bookmarkStart"))
                            )
                            if root is not None
                            else ()
                        )
                    override = story_override(config, kind, variant)
                    if override and reference is None:
                        names = tuple(registry.reserve_bookmark(name) for name in names)
                    previous[key] = names
        return set(registry._bookmark_names)


def story_override(config: RenderConfig, kind: str, variant: str) -> bool:
    settings = getattr(config, kind)
    if variant == "default":
        return bool(
            settings.enabled
            or settings.text
            or (
                (settings.document_title or settings.section_title)
                if kind == "header"
                else (settings.page_number or settings.num_pages or settings.page_x_of_y)
            )
        )
    return bool(
        getattr(settings, "different_first_page" if variant == "first" else "different_odd_even")
        and getattr(settings, "first_page_text" if variant == "first" else "even_page_text")
        is not None
    )
