from io import BytesIO
from zipfile import ZipFile

from docx import Document
from docx.oxml.ns import qn
from lxml import etree
import pytest

from mddocx import Compiler, RenderConfig
from mddocx.ooxml.fields import add_bookmark


NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}


def _config(root, keys=("a", "b")):
    path = root / "references.bib"
    path.write_text(
        f"@book{{{keys[0]},title={{Alpha}},author={{Able, A}},year={{2020}}}}\n"
        f"@book{{{keys[1]},title={{Beta}},author={{Baker, B}},year={{2021}}}}\n",
        encoding="utf-8",
    )
    config = RenderConfig()
    config.citations.bibliography = path
    config.citations.style = "numeric"
    config.citations.auto_bibliography = True
    return config


def _xml(blob, part="word/document.xml"):
    with ZipFile(BytesIO(blob)) as package:
        return etree.fromstring(package.read(part))


@pytest.mark.parametrize("position", ["before", "between", "after"])
def test_bibliography_position_does_not_change_citation_order_or_drop_later_entries(
    tmp_path, position
):
    config = _config(tmp_path)
    blocks = ["First [@b].", "Then [@a]."]
    blocks.insert({"before": 0, "between": 1, "after": 2}[position], "```mddocx-bibliography\n```")
    result = Compiler(config).compile_string("\n\n".join(blocks))
    document = Document(BytesIO(result.output_bytes))
    text = [p.text for p in document.paragraphs]
    assert "First [1]." in text and "Then [2]." in text
    entries = [line for line in text if line.startswith("[")]
    assert len(entries) == 2
    assert entries[0].startswith("[1] Baker, B") and "Beta" in entries[0]
    assert entries[1].startswith("[2] Able, A") and "Alpha" in entries[1]
    assert text.count("References") == 1


def test_note_citations_are_numbered_at_their_first_source_reference(tmp_path):
    config = _config(tmp_path)
    result = Compiler(config).compile_string(
        "First note.[^note]\n\nBody [@a].\n\n[^note]: Note [@b]."
    )
    root = _xml(result.output_bytes)
    notes = _xml(result.output_bytes, "word/footnotes.xml")
    assert "Body [2]." in "".join(root.xpath(".//w:t/text()", namespaces=NS))
    assert "Note [1]." in "".join(notes.xpath(".//w:t/text()", namespaces=NS))
    text = [p.text for p in Document(BytesIO(result.output_bytes)).paragraphs]
    assert next(line for line in text if line.startswith("[1]")).startswith("[1] Baker")


@pytest.mark.parametrize("keys", [("a-b", "a_b"), ("key" * 20 + "a", "key" * 20 + "b")])
def test_colliding_citation_key_bookmarks_link_to_distinct_bibliography_entries(tmp_path, keys):
    config = _config(tmp_path, keys)
    result = Compiler(config).compile_string(f"First [@{keys[0]}], then [@{keys[1]}].")
    root = _xml(result.output_bytes)
    links = root.xpath(".//w:hyperlink/@w:anchor", namespaces=NS)
    assert len(links) == len(set(links)) == 2
    bookmarks = {
        node.get(qn("w:name")): "".join(node.getparent().xpath(".//w:t/text()", namespaces=NS))
        for node in root.iter(qn("w:bookmarkStart"))
    }
    assert "Alpha" in bookmarks[links[0]] and "Beta" in bookmarks[links[1]]
    assert all(len(name) <= 40 for name in bookmarks)


@pytest.mark.parametrize("reserved_in", ["source", "template"])
def test_citations_do_not_reuse_source_or_template_bookmarks(tmp_path, reserved_in):
    config = _config(tmp_path)
    source = "Text [@a]."
    if reserved_in == "source":
        source = "# Existing {#cite_a}\n\n" + source
    else:
        template = Document()
        add_bookmark(template.sections[0].header.paragraphs[0], "cite_a", 50)
        config.template = tmp_path / "company.docx"
        template.save(config.template)
    result = Compiler(config).compile_string(source)
    root = _xml(result.output_bytes)
    (anchor,) = root.xpath(".//w:hyperlink/@w:anchor", namespaces=NS)
    assert anchor != "cite_a"
    (bookmark,) = root.xpath(".//w:bookmarkStart[@w:name=$name]", namespaces=NS, name=anchor)
    assert "Alpha" in "".join(bookmark.getparent().xpath(".//w:t/text()", namespaces=NS))


def test_unused_footnote_citations_do_not_create_a_bibliography(tmp_path):
    config = _config(tmp_path)
    result = Compiler(config).compile_string("Body.\n\n[^unused]: Never used [@a].")
    assert [p.text for p in Document(BytesIO(result.output_bytes)).paragraphs] == ["Body."]


def test_previous_project_cache_rebuilds_for_citation_plan(tmp_path, monkeypatch):
    import mddocx.project as project

    _config(tmp_path)
    (tmp_path / "main.md").write_text(
        "```mddocx-bibliography\n```\n\nRead [@b], then [@a].", encoding="utf-8"
    )
    manifest = tmp_path / "mddocx.yml"
    manifest.write_text(
        "version: 1\nsources: [main.md]\nrender:\n  bibliography: references.bib\n  citation_style: numeric\n",
        encoding="utf-8",
    )
    with monkeypatch.context() as legacy:
        legacy.setattr(project, "_PROJECT_ENGINE_VERSION", "mddocx-project-v31")
        old = project.build_project(manifest)
        assert project.build_project(manifest).skipped
    updated = project.build_project(manifest)
    assert updated.built and updated.fingerprint != old.fingerprint
    assert project.build_project(manifest).skipped


def test_bookmark_suffix_allocation_respects_previously_reserved_suffixes():
    from mddocx.references import ReferenceRegistry

    references = ReferenceRegistry()
    assert [
        references.reserve_bookmark(name) for name in ["base", "base_2", "base", "base", "base_2"]
    ] == ["base", "base_2", "base_3", "base_4", "base_2_2"]
