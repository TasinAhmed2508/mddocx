"""Read paragraph outline levels independently from the package's Word styles."""

from __future__ import annotations

import posixpath
from urllib.parse import unquote

from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml.ns import qn
from lxml import etree

from .package import DOCUMENT_RELS_PART
from .utils import builtin_heading_level


class ParagraphStyleReader:
    def __init__(self, roots: dict[str, etree._Element]):
        self.issues: set[tuple[str, str]] = set()
        self.part = DOCUMENT_RELS_PART
        self._styles: dict[str, etree._Element] = {}
        self._cache: dict[str, int | None] = {}
        self._builtin: dict[str, int] = {}
        self._default: str | None = None
        self._default_outline: etree._Element | None = None
        relationships = roots.get(DOCUMENT_RELS_PART)
        if relationships is None:
            return
        style_relationships = [
            relation
            for relation in relationships
            if relation.get("Type") == RELATIONSHIP_TYPE.STYLES
        ]
        if len(style_relationships) > 1:
            self._issue("Multiple Word styles relationships make outline checks ambiguous.")
        for relation in style_relationships:
            if (relation.get("TargetMode") or "").lower() == "external":
                self._issue("External Word styles cannot be checked offline.")
                return
            target = unquote(relation.get("Target", ""))
            part = posixpath.normpath(
                target.lstrip("/") if target.startswith("/") else "word/" + target
            )
            self.part = part
            root = roots.get(part)
            if root is None or root.tag != qn("w:styles"):
                self._issue("The document's Word styles part is missing or invalid.")
                return
            self._default_outline = root.find(
                f"{qn('w:docDefaults')}/{qn('w:pPrDefault')}/{qn('w:pPr')}/{qn('w:outlineLvl')}"
            )
            for style in root.findall(qn("w:style")):
                ident = style.get(qn("w:styleId"))
                if not ident or style.get(qn("w:type"), "paragraph") != "paragraph":
                    continue
                if ident in self._styles:
                    self._issue("Duplicate Word paragraph style IDs make outline checks ambiguous.")
                self._styles[ident] = style
                name = style.find(qn("w:name"))
                native = builtin_heading_level(name.get(qn("w:val")) if name is not None else None)
                if native is not None:
                    self._builtin[ident] = native
                if style.get(qn("w:default"), "").lower() in {"1", "true", "on"}:
                    self._default = ident
            break

    def outline_level(self, paragraph: etree._Element) -> int | None:
        properties = paragraph.find(qn("w:pPr"))
        outline = None
        if properties is not None:
            outline = properties.find(qn("w:outlineLvl"))
            style = properties.find(qn("w:pStyle"))
            ident = style.get(qn("w:val")) if style is not None else None
        else:
            ident = None
        if ident and ident not in self._styles:
            self._issue(
                "A paragraph refers to a missing Word paragraph style.", "word/document.xml"
            )
            ident = None
        ident = ident or self._default
        native = self._builtin.get(ident or "")
        if native is not None:
            level = self._style_level(ident)
            if outline is not None and self._level(outline, "word/document.xml") != native:
                self._issue(
                    "A direct outline level conflicts with a built-in Word heading.",
                    "word/document.xml",
                )
            return level
        if outline is not None:
            return self._level(outline, "word/document.xml")
        return self._style_level(ident)

    def _style_level(self, ident: str | None) -> int | None:
        chain = []
        seen = set()
        while ident:
            if ident in self._cache:
                level = self._cache[ident]
                break
            if ident in seen:
                self._issue("A cyclic Word paragraph style hierarchy prevents outline checks.")
                level = None
                break
            seen.add(ident)
            chain.append(ident)
            style = self._styles.get(ident)
            if style is None:
                self._issue("A Word paragraph style refers to a missing base style.")
                level = self._level(self._default_outline)
                break
            outline = style.find(f"{qn('w:pPr')}/{qn('w:outlineLvl')}")
            if ident in self._builtin:
                level = self._builtin[ident]
                if outline is not None and self._level(outline) != level:
                    self._issue("A stored outline level conflicts with a built-in Word heading.")
                break
            if outline is not None:
                level = self._level(outline)
                break
            base = style.find(qn("w:basedOn"))
            ident = base.get(qn("w:val")) if base is not None else None
        else:
            level = self._level(self._default_outline)
        for item in chain:
            self._cache[item] = level
        return level

    def _level(self, outline: etree._Element | None, part: str | None = None) -> int | None:
        if outline is None:
            return None
        try:
            level = int(outline.get(qn("w:val"), ""))
        except ValueError:
            level = -1
        if not 0 <= level <= 9:
            self._issue("Invalid Word outline level; expected an integer from 0 through 9.", part)
            return None
        return level if level < 9 else None

    def _issue(self, message: str, part: str | None = None) -> None:
        self.issues.add((part or self.part, message))
