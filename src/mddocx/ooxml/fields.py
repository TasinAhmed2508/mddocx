from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
import re

from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.text.run import Run
from lxml import etree

from mddocx.ooxml.sequence import insert_ordered
from mddocx.ooxml.text import clean_xml_text


_FIELD_SWITCHES = {
    "TOC": {"o", "h", "z", "u"},
    "SEQ": {"*", "c", "r", "s"},
    "REF": {"h"},
    "STYLEREF": {"n"},
    "DATE": {"@"},
    "CREATEDATE": {"@"},
    "SAVEDATE": {"@"},
    "FILENAME": {"p"},
    **{
        name: set()
        for name in ("PAGE", "NUMPAGES", "SECTION", "SECTIONPAGES", "AUTHOR", "DOCPROPERTY")
    },
}
_FIELD_TOKEN = re.compile(r'"[^"]*"|\S+')
_RUN, _CHAR, _CODE, _SIMPLE = map(qn, ("w:r", "w:fldChar", "w:instrText", "w:fldSimple"))


@dataclass(frozen=True, slots=True)
class WordField:
    words: tuple[str, ...]
    result: list[etree._Element | WordField]
    begin: etree._Element | None = field(default=None, compare=False, repr=False)
    end: etree._Element | None = field(default=None, compare=False, repr=False)


@dataclass(slots=True)
class _OpenField:
    instruction: list[str] = field(default_factory=list)
    result: list[etree._Element | WordField] = field(default_factory=list)
    separated: bool = False
    begin: etree._Element | None = None


def _field_words(instruction: str) -> tuple[str, ...]:
    words = _FIELD_TOKEN.findall(instruction)
    if not words or any(ord(char) < 32 or ord(char) == 127 for char in instruction):
        return ()

    def normalize(word: str) -> str:
        if word.startswith("\\"):
            return word.lower()
        return (
            word[1:-1] if len(word) >= 2 and word.startswith('"') and word.endswith('"') else word
        )

    return (words[0].upper(), *(normalize(word) for word in words[1:]))


def read_field_content(
    parent: etree._Element | Iterable[etree._Element],
) -> Iterator[etree._Element | WordField]:
    """Group paragraph fields and preserve the order of content outside them."""
    yield from _group_fields(
        node for child in parent for node in (child if child.tag == _RUN else (child,))
    )


def read_field_instructions(root: etree._Element) -> Iterator[tuple[str, ...]]:
    """Read instructions across a complete Word story, including multi-paragraph fields."""
    for item in read_story_fields(root):
        yield item.words


def read_story_fields(root: etree._Element) -> Iterator[WordField]:
    """Read complete fields and their bounds without moving their XML nodes."""
    walker = etree.iterwalk(root, events=("start",), tag=(_CHAR, _CODE, _SIMPLE))

    def field_nodes() -> Iterator[etree._Element]:
        for _, node in walker:
            if node.tag == _SIMPLE:
                walker.skip_subtree()
            yield node

    pending = [iter(_group_fields(field_nodes()))]
    while pending:
        item = next(pending[-1], None)
        if item is None:
            pending.pop()
        elif isinstance(item, WordField):
            yield item
            if item.result:
                pending.append(iter(item.result))


def _group_fields(nodes: Iterable[etree._Element]) -> Iterator[etree._Element | WordField]:
    stack: list[_OpenField] = []
    for node in nodes:
        item: etree._Element | WordField = node
        if node.tag == _CHAR:
            kind = node.get(qn("w:fldCharType"))
            if kind == "begin":
                stack.append(_OpenField(begin=node))
            elif kind == "separate" and stack:
                stack[-1].separated = True
            if kind != "end" or not stack:
                continue
            closed = stack.pop()
            item = WordField(
                _field_words("".join(closed.instruction)),
                closed.result if closed.separated else [],
                closed.begin,
                node,
            )
        elif node.tag == _CODE and stack and not stack[-1].separated:
            stack[-1].instruction.append(node.text or "")
            continue
        elif node.tag == _SIMPLE:
            item = WordField(
                _field_words(node.get(qn("w:instr"), "")),
                list(read_field_content(node)),
                node,
                node,
            )
        if stack:
            stack[-1].result.append(item)
        else:
            yield item
    for unclosed in stack:
        # An incomplete field does not define a reference or sequence.
        yield from (item for item in unclosed.result if not isinstance(item, WordField))


def field_instruction_issue(instruction: str) -> str | None:
    """Return the first problem in a field instruction emitted by mddocx."""
    if any(ord(char) < 32 or ord(char) == 127 for char in instruction):
        return "control character in field instruction"
    tokens = _FIELD_TOKEN.findall(instruction)
    command = tokens[0].upper() if tokens else ""
    if command not in _FIELD_SWITCHES:
        return f"unsupported field command {command!r}"
    for token in tokens[1:]:
        if token.startswith("\\") and token[1:].lower() not in _FIELD_SWITCHES[command]:
            return f"unsupported {command} switch {token!r}"
    return None


def add_hyperlink(
    paragraph,
    text: str | None,
    url: str,
    bold: bool = False,
    italic: bool = False,
    strike: bool = False,
    font_name: str | None = None,
    rtl: bool = False,
):
    part = paragraph.part
    r_id = part.relate_to(url, RT.HYPERLINK, is_external=True)
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)
    if text is not None:
        append_hyperlink_text(
            hyperlink, text, bold=bold, italic=italic, strike=strike, font_name=font_name, rtl=rtl
        )
    paragraph._p.append(hyperlink)
    return hyperlink


def append_hyperlink_text(
    hyperlink, text: str, *, bold=False, italic=False, strike=False, font_name=None, rtl=False
):
    run = OxmlElement("w:r")
    r_pr = OxmlElement("w:rPr")
    insert_ordered(run, r_pr)
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "0563C1")
    insert_ordered(r_pr, color)
    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    insert_ordered(r_pr, underline)
    if font_name:
        fonts = OxmlElement("w:rFonts")
        fonts.set(qn("w:ascii"), font_name)
        fonts.set(qn("w:hAnsi"), font_name)
        if rtl:
            fonts.set(qn("w:cs"), font_name)
        insert_ordered(r_pr, fonts)
    if bold:
        insert_ordered(r_pr, OxmlElement("w:b"))
    if italic:
        insert_ordered(r_pr, OxmlElement("w:i"))
    if strike:
        insert_ordered(r_pr, OxmlElement("w:strike"))
    if rtl:
        rtl_el = OxmlElement("w:rtl")
        rtl_el.set(qn("w:val"), "1")
        insert_ordered(r_pr, rtl_el)
    t = OxmlElement("w:t")
    t.set(qn("xml:space"), "preserve")
    t.text = text
    run.append(t)
    hyperlink.append(run)
    return run


def add_field(
    paragraph, instruction: str, placeholder: str | None = None, dirty: bool = True
) -> Run | None:
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    if dirty:
        begin.set(qn("w:dirty"), "true")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = instruction
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")

    r1 = OxmlElement("w:r")
    r1.append(begin)
    r2 = OxmlElement("w:r")
    r2.append(instr)
    r3 = OxmlElement("w:r")
    r3.append(separate)
    paragraph._p.extend([r1, r2, r3])
    result = paragraph.add_run(clean_xml_text(placeholder)) if placeholder else None
    r4 = OxmlElement("w:r")
    r4.append(end)
    paragraph._p.append(r4)
    return result


def add_page_number(paragraph) -> None:
    add_field(paragraph, " PAGE ", "1")


def add_toc(paragraph, min_level: int = 1, max_level: int = 3) -> None:
    minimum = max(1, min(9, int(min_level)))
    maximum = max(minimum, min(9, int(max_level)))
    add_field(
        paragraph, f' TOC \\o "{minimum}-{maximum}" \\h \\z \\u ', "Update this field in Word"
    )


def add_style_ref(paragraph, style_name: str = "MD Heading 1") -> None:
    add_field(paragraph, f' STYLEREF "{style_name}" ', "Section")


def bookmark_name(text: str, fallback_index: int) -> str:
    safe = re.sub(r"[^A-Za-z0-9_]", "_", text).strip("_")
    if not safe or not safe[0].isalpha():
        safe = f"Heading_{fallback_index}_{safe}"
    return safe[:40]


def add_bookmark(paragraph, name: str, bookmark_id: int) -> None:
    start = OxmlElement("w:bookmarkStart")
    start.set(qn("w:id"), str(bookmark_id))
    start.set(qn("w:name"), name)
    end = OxmlElement("w:bookmarkEnd")
    end.set(qn("w:id"), str(bookmark_id))
    # CT_P requires w:pPr first; a bookmark that precedes paragraph properties
    # is invalid WordprocessingML and some consumers reject the paragraph.
    properties = paragraph._p.find(qn("w:pPr"))
    if properties is None:
        paragraph._p.insert(0, start)
    else:
        properties.addnext(start)
    paragraph._p.append(end)


def add_internal_hyperlink(paragraph, text: str | None, anchor: str):
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("w:anchor"), anchor)
    if text is not None:
        append_hyperlink_text(hyperlink, text)
    paragraph._p.append(hyperlink)
    return hyperlink


def add_ref_field(paragraph, bookmark: str, placeholder: str, hyperlink: bool = True) -> Run | None:
    switch = " \\h" if hyperlink else ""
    return add_field(paragraph, f" REF {bookmark}{switch} ", placeholder)


def add_seq_field(
    paragraph,
    label: str,
    placeholder: str,
    bookmark: str | None = None,
    bookmark_id: int | None = None,
) -> None:
    if bookmark and bookmark_id is not None:
        start = OxmlElement("w:bookmarkStart")
        start.set(qn("w:id"), str(bookmark_id))
        start.set(qn("w:name"), bookmark)
        paragraph._p.append(start)
    add_field(paragraph, f" SEQ {label} \\* ARABIC ", placeholder)
    if bookmark and bookmark_id is not None:
        end = OxmlElement("w:bookmarkEnd")
        end.set(qn("w:id"), str(bookmark_id))
        paragraph._p.append(end)


def add_hidden_field(paragraph, instruction: str, placeholder: str = "") -> None:
    """Insert a Word field whose result is hidden but whose sequence side effect remains."""

    def hidden_run(child):
        run = OxmlElement("w:r")
        rpr = OxmlElement("w:rPr")
        vanish = OxmlElement("w:vanish")
        vanish.set(qn("w:val"), "1")
        rpr.append(vanish)
        run.append(rpr)
        run.append(child)
        return run

    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    begin.set(qn("w:dirty"), "true")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = instruction
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    paragraph._p.extend([hidden_run(begin), hidden_run(instr), hidden_run(separate)])
    if placeholder:
        t = OxmlElement("w:t")
        t.text = placeholder
        paragraph._p.append(hidden_run(t))
    paragraph._p.append(hidden_run(end))


def add_num_pages(paragraph) -> None:
    add_field(paragraph, " NUMPAGES ", "1")


def add_page_x_of_y(paragraph) -> None:
    paragraph.add_run("Page ")
    add_page_number(paragraph)
    paragraph.add_run(" of ")
    add_num_pages(paragraph)


def add_named_field(paragraph, name: str, placeholder: str = "") -> None:
    name = name.upper().strip()
    instructions = {
        "DATE": r' DATE \@ "MMMM d, yyyy" ',
        "CREATEDATE": r' CREATEDATE \@ "MMMM d, yyyy" ',
        "SAVEDATE": r' SAVEDATE \@ "MMMM d, yyyy" ',
        "AUTHOR": " AUTHOR ",
        "NUMPAGES": " NUMPAGES ",
        "SECTION": " SECTION ",
        "SECTIONPAGES": " SECTIONPAGES ",
        "FILENAME": r" FILENAME \p ",
        "TITLE": ' DOCPROPERTY "Title" ',
        "SUBJECT": ' DOCPROPERTY "Subject" ',
    }
    instruction = instructions.get(name)
    if instruction is None:
        if name.startswith("DOCPROPERTY:"):
            prop = name.split(":", 1)[1].strip().replace('"', "")
            instruction = f' DOCPROPERTY "{prop}" '
        else:
            return
    add_field(paragraph, instruction, placeholder)


_FIELD_TOKEN_RE = re.compile(
    r"\{(PAGE|NUMPAGES|DATE|CREATEDATE|SAVEDATE|AUTHOR|SECTION|SECTIONPAGES|FILENAME|TITLE|SUBJECT|DOCPROPERTY:[A-Za-z0-9 _.-]+)\}",
    re.I,
)


def render_field_template(paragraph, text: str, placeholders: dict[str, str] | None = None) -> None:
    """Render a small safe field-template language into native Word fields."""
    text = clean_xml_text(text or "")
    placeholders = {k.upper(): v for k, v in (placeholders or {}).items()}
    pos = 0
    for match in _FIELD_TOKEN_RE.finditer(text or ""):
        if match.start() > pos:
            paragraph.add_run(text[pos : match.start()])
        name = match.group(1).upper()
        if name == "PAGE":
            add_page_number(paragraph)
        else:
            add_named_field(paragraph, name, placeholders.get(name, ""))
        pos = match.end()
    if pos < len(text or ""):
        paragraph.add_run(text[pos:])


def add_chapter_seq_field(
    paragraph,
    label: str,
    chapter_placeholder: str,
    item_placeholder: str,
    bookmark: str | None = None,
    bookmark_id: int | None = None,
) -> None:
    """Emit chapter-scoped numbering from the source-heading sequence."""
    if bookmark and bookmark_id is not None:
        start = OxmlElement("w:bookmarkStart")
        start.set(qn("w:id"), str(bookmark_id))
        start.set(qn("w:name"), bookmark)
        paragraph._p.append(start)
    add_field(paragraph, r" SEQ Section \c ", chapter_placeholder)
    paragraph.add_run(".")
    switch = r"\r 1 \s 1" if str(item_placeholder) == "1" else r"\s 1"
    add_field(paragraph, f" SEQ {label} \\* ARABIC {switch} ", item_placeholder)
    if bookmark and bookmark_id is not None:
        end = OxmlElement("w:bookmarkEnd")
        end.set(qn("w:id"), str(bookmark_id))
        paragraph._p.append(end)
