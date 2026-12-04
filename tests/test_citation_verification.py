from io import BytesIO
import json

from docx import Document
from docx.oxml.ns import qn
from lxml import etree
import pytest

from mddocx import Compiler, RenderConfig
from mddocx.cli import main
from mddocx.diagnostics import MddocxError
from mddocx.inspection import NS
from mddocx.ooxml.package import read_parts, write_parts
from mddocx.render.renderer import DocxRenderer


def _case(tmp_path, text, *, style="numeric", links=True, include="cited", auto=True):
    bibliography = tmp_path / "refs.bib"
    bibliography.write_text(
        "@book{a,title={Alpha},author={Able, A},year={2020},doi={10.1234/alpha}}\n"
        "@book{b,title={Beta},author={Baker, B},year={2021},url={https://example.org/beta}}\n"
        "@book{c,title={Gamma},author={Carter, C},year={2022}}\n",
        encoding="utf-8",
    )
    source = tmp_path / "report.md"
    source.write_text(text, encoding="utf-8")
    config = RenderConfig()
    config.citations.bibliography = "refs.bib"
    config.citations.style = style
    config.citations.hyperlink_citations = links
    config.citations.hyperlink_doi_and_url = links
    config.citations.bibliography_include = include
    config.citations.auto_bibliography = auto
    compiler = Compiler(config)
    blob = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    return source, compiler, blob


@pytest.mark.parametrize("style", ["numeric", "ieee", "author-year", "apa", "chicago"])
@pytest.mark.parametrize("links", [True, False])
def test_citations_and_linked_bibliography_verify_without_rendering(
    tmp_path, monkeypatch, style, links
):
    source, compiler, blob = _case(
        tmp_path, "First [@b, p. 12]. Then [@a; @b].\n\nLast [@a].", style=style, links=links
    )

    def unexpected_render(*args, **kwargs):
        pytest.fail("Verification must read the DOCX independently without a renderer")

    monkeypatch.setattr(DocxRenderer, "render", unexpected_render)
    monkeypatch.setattr("socket.create_connection", unexpected_render)
    monkeypatch.setattr("urllib.request.urlopen", unexpected_render)
    result = compiler.verify(source, blob)
    assert result.ok, result.to_json()
    assert result.checked_units == 5


@pytest.mark.parametrize(
    "text",
    [
        "```mddocx-bibliography\n```\n\nFirst [@b].\n\nThen [@a].",
        "First [@b].\n\n```mddocx-bibliography\n```\n\nThen [@a].",
        "First [@b].\n\n# References\n\n```mddocx-bibliography\n```\n\nThen [@a].",
        "First [@b].\n\n```mddocx-bibliography\n```\n\n```mddocx-bibliography\n```",
        "First.[^n]\n\nBody [@a].\n\n[^n]: Note [@b].",
        "# References\n\n| Table |\n| --- |\n| Text [@b] |\n\n```mddocx-bibliography\n```",
        "```mddocx-bibliography\n```",
        "No references.[^unused]\n\n[^unused]: Unused [@a].",
    ],
)
def test_bibliography_placement_and_note_citations_verify(tmp_path, text):
    source, compiler, blob = _case(tmp_path, text)
    result = compiler.verify(source, blob)
    assert result.ok, result.to_json()


def test_all_entries_and_disabled_auto_bibliography_verify(tmp_path):
    source, compiler, blob = _case(tmp_path, "Only [@b].", include="all")
    assert compiler.verify(source, blob).ok
    assert "Gamma" in "\n".join(p.text for p in Document(BytesIO(blob)).paragraphs)
    source, compiler, blob = _case(tmp_path, "Only [@b].", auto=False)
    assert compiler.verify(source, blob).ok
    assert len(Document(BytesIO(blob)).paragraphs) == 1


@pytest.mark.parametrize(
    "edit",
    [
        "citation-text",
        "citation-target",
        "entry-text",
        "missing-entry",
        "bookmark",
        "range",
        "swap",
        "doi",
    ],
)
def test_independent_edits_to_citations_and_bibliography_are_detected(tmp_path, edit):
    source, compiler, blob = _case(
        tmp_path, "Read [@b].\n\n```mddocx-bibliography\n```\n\nThen [@a]."
    )
    assert compiler.verify(source, blob).ok
    parts = read_parts(blob)
    root = etree.fromstring(parts["word/document.xml"])
    citation = root.find(".//w:hyperlink[@w:anchor]", NS)
    entries = root.xpath(".//w:p[w:bookmarkStart[starts-with(@w:name, 'cite_')]]", namespaces=NS)
    if edit == "citation-text":
        citation.find(".//w:t", NS).text = "[99]"
    elif edit == "citation-target":
        citation.set(qn("w:anchor"), "cite_a")
    elif edit == "entry-text":
        entries[0].find(".//w:t", NS).text = "Replaced book"
    elif edit == "missing-entry":
        entries[0].getparent().remove(entries[0])
    elif edit == "bookmark":
        for marker in list(entries[0]):
            if marker.tag in {qn("w:bookmarkStart"), qn("w:bookmarkEnd")}:
                entries[0].remove(marker)
    elif edit == "range":
        start = entries[0].find("w:bookmarkStart", NS)
        end = entries[0].find("w:bookmarkEnd", NS)
        end.addprevious(start)
    elif edit == "swap":
        first, second = (entry.find("w:bookmarkStart", NS) for entry in entries)
        name = first.get(qn("w:name"))
        first.set(qn("w:name"), second.get(qn("w:name")))
        second.set(qn("w:name"), name)
    else:
        rel_part = "word/_rels/document.xml.rels"
        relationships = etree.fromstring(parts[rel_part])
        relation = next(item for item in relationships if "doi.org" in item.get("Target", ""))
        relation.set("Target", "https://doi.org/10.1234/wrong")
        parts[rel_part] = etree.tostring(relationships)
    parts["word/document.xml"] = etree.tostring(root)
    if edit in {"missing-entry", "bookmark"}:
        with pytest.raises(MddocxError, match="DOCX414"):
            compiler.verify(source, write_parts(parts))
        return
    result = compiler.verify(source, write_parts(parts))
    assert not result.ok
    assert any(item.code in {"VERIFY301", "VERIFY303"} for item in result.findings)
    assert not any(item.code == "VERIFY304" for item in result.findings)
    assert all(item.part == "word/document.xml" for item in result.findings)
    if edit in {"citation-text", "citation-target"}:
        assert any(item.line == 1 and item.source_file == str(source) for item in result.findings)


def test_unresolved_citations_remain_incomplete_coverage(tmp_path):
    source, compiler, blob = _case(tmp_path, "Missing [@unknown].")
    result = compiler.verify(source, blob)
    assert not result.ok
    assert any(item.code == "VERIFY304" and item.line == 1 for item in result.findings)


@pytest.mark.parametrize("edit", ["entry", "bookmark"])
def test_valid_package_with_an_unlinked_bibliography_deletion_reports_drift(tmp_path, edit):
    source, compiler, blob = _case(tmp_path, "Read [@b].", links=False)
    parts = read_parts(blob)
    root = etree.fromstring(parts["word/document.xml"])
    bookmark = root.find(".//w:bookmarkStart[@w:name='cite_b']", NS)
    paragraph = bookmark.getparent()
    if edit == "entry":
        paragraph.getparent().remove(paragraph)
    else:
        paragraph.remove(bookmark)
        paragraph.remove(paragraph.find("w:bookmarkEnd", NS))
    parts["word/document.xml"] = etree.tostring(root)
    result = compiler.verify(source, write_parts(parts))
    assert not result.ok
    assert any(item.code in {"VERIFY301", "VERIFY303"} for item in result.findings)


def test_citation_cli_conversion_and_verification_use_the_same_arguments(tmp_path, capsys):
    source, _, _ = _case(tmp_path, "First [@b], then [@a].")
    output = source.with_suffix(".docx")
    options = [
        "--bibliography",
        "refs.bib",
        "--citation-style",
        "numeric",
        "--bibliography-include",
        "all",
        "--auto-bibliography",
    ]
    assert main([str(source), "-o", str(output), *options]) == 0
    capsys.readouterr()
    assert main(["verify", str(source), str(output), *options, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"]
    assert main(["verify", str(source), str(output), "--json"]) == 3
    assert not json.loads(capsys.readouterr().out)["ok"]


@pytest.mark.parametrize("missing", [False, True])
def test_local_csl_verification_is_independent_and_reports_style_fallback(tmp_path, missing):
    source, compiler, _ = _case(tmp_path, "First [@b], then [@a].")
    compiler.config.citations.style_file = tmp_path / "numeric.csl"
    if not missing:
        compiler.config.citations.style_file.write_text(
            '<style xmlns="http://purl.org/net/xbiblio/csl" version="1.0" class="in-text">'
            "<info><title>Local numeric</title><id>urn:test:numeric</id></info>"
            '<citation><layout prefix="[" suffix="]"><text variable="citation-number"/>'
            '</layout></citation><bibliography><layout><text variable="citation-number"/>'
            '<text variable="title" prefix=" "/></layout></bibliography></style>',
            encoding="utf-8",
        )
    blob = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    result = compiler.verify(source, blob)
    assert result.ok is not missing, result.to_json()
    if missing:
        assert any(item.code == "CITE205" for item in result.diagnostics)
        assert any(item.code == "VERIFY304" for item in result.findings)
    else:
        assert [p.text for p in Document(BytesIO(blob)).paragraphs] == [
            "First [1], then [2].",
            "References",
            "1 Beta",
            "2 Alpha",
        ]


def test_front_matter_citation_settings_are_used_by_verification(tmp_path):
    source, _, _ = _case(
        tmp_path,
        "---\nbibliography: refs.bib\ncitation_style: numeric\nauto_bibliography: true\n---\n\nRead [@b].",
    )
    compiler = Compiler()
    blob = compiler.compile_file(source, source.with_suffix(".docx")).output_bytes
    assert compiler.verify(source, blob).ok
