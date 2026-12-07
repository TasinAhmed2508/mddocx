from io import BytesIO

from docx import Document
from docx.oxml.ns import qn
from PIL import Image as RasterImage
import pytest

from mddocx import Compiler
from mddocx.ast.base import iter_nodes
from mddocx.ast.block import (
    BibliographyBlock,
    Callout,
    CodeBlock,
    DefinitionList,
    Heading,
    Paragraph,
)
from mddocx.ast.inline import Image, Text


@pytest.mark.parametrize("marker", ["```", "`````", "~~~", "~~~~~"])
@pytest.mark.parametrize("container", ["body", "quote", "list"])
def test_compatibility_syntax_inside_native_fences_is_literal(tmp_path, marker, container):
    literal = (
        "Term\n: definition\n\n::: note Title\nLiteral note\n:::\n\n"
        "::: bibliography\nLiteral selection\n:::\n``` not a closer\n~~~ not a closer"
    )
    if len(marker) > 3:
        literal += "\n" + marker[0] * 3
    fenced = f"{marker}text\n{literal}\n{marker}"
    if container == "quote":
        fenced = "\n".join("> " + line for line in fenced.splitlines())
    elif container == "list":
        first, *rest = fenced.splitlines()
        fenced = "- " + first + "\n" + "\n".join("  " + line for line in rest)
    markdown = fenced + "\n\nFollowing paragraph.\n"
    source = tmp_path / "example.md"
    source.write_text(markdown, encoding="utf-8")
    compiler = Compiler()
    parsed = compiler.parse_file(source).document
    codes = [node for node in iter_nodes(parsed) if isinstance(node, CodeBlock)]
    assert [node.code for node in codes] == [literal]
    assert not any(
        isinstance(node, (DefinitionList, Callout, BibliographyBlock))
        for node in iter_nodes(parsed)
    )
    following = parsed.children[-1]
    assert isinstance(following, Paragraph)
    assert following.children[0].text == "Following paragraph."
    assert following.source.line == markdown.splitlines().index("Following paragraph.") + 1
    result = compiler.compile_file(source, source.with_suffix(".docx"))
    document = Document(BytesIO(result.output_bytes))
    prefix = "\n" if container == "list" else ""
    assert (
        "\n".join(p.text for p in document.paragraphs)
        == prefix + literal + "\nFollowing paragraph."
    )
    assert compiler.verify(source, result.output_bytes).ok


@pytest.mark.parametrize("indent", ["    ", "\t"])
def test_indented_compatibility_examples_remain_code(tmp_path, indent):
    literal = "Term\n: definition\n::: note Title\nLiteral note\n:::\n::: bibliography\n:::"
    markdown = "\n".join(indent + line for line in literal.splitlines()) + "\n\nAfter."
    parsed = Compiler().parse_string(markdown).document
    assert isinstance(parsed.children[0], CodeBlock)
    assert parsed.children[0].code == literal
    assert isinstance(parsed.children[1], Paragraph)


def test_semantic_blocks_keep_native_container_and_original_source_positions(tmp_path):
    markdown = (
        "---\nsubject: Proof\n---\nTerm\n: definition\n\nSecond\n: body\n\n"
        "::: note Notice\nInside\n\n~~~~text\n::: bibliography\n::: note Literal\n:::\n~~~~\n\n"
        "::: tip Nested\nNested body\n:::\n\nStill inside\n:::\n\n::: bibliography\n:::\n\n# After\n"
    )
    source = tmp_path / "locations.md"
    source.write_text(markdown, encoding="utf-8")
    parsed = Compiler().parse_file(source).document
    definitions, callout, bibliography, heading = parsed.children
    assert isinstance(definitions, DefinitionList)
    assert [item.source.line for item in definitions.items] == [4, 7]
    assert [item.definition[0].source.line for item in definitions.items] == [5, 8]
    assert isinstance(callout, Callout) and callout.title == "Notice"
    assert callout.source.line == 10
    assert any(isinstance(node, Callout) and node.kind == "tip" for node in callout.children)
    assert next(node for node in callout.children if isinstance(node, CodeBlock)).code == (
        "::: bibliography\n::: note Literal\n:::"
    )
    assert isinstance(bibliography, BibliographyBlock)
    assert bibliography.source.line == markdown.splitlines().index("::: bibliography", 20) + 1
    assert isinstance(heading, Heading)
    assert heading.source.line == markdown.splitlines().index("# After") + 1


@pytest.mark.parametrize("container", ["quote", "list"])
def test_semantic_blocks_inside_markdown_containers(container):
    text = "Term\n: definition\n\n::: note Title\nBody\n:::"
    if container == "quote":
        text = "\n".join("> " + line for line in text.splitlines())
    else:
        text = "- " + text.replace("\n", "\n  ")
    nodes = list(iter_nodes(Compiler().parse_string(text).document))
    assert any(isinstance(node, DefinitionList) for node in nodes)
    assert any(isinstance(node, Callout) and node.title == "Title" for node in nodes)


def _compile_html(tmp_path, markup):
    RasterImage.new("RGB", (12, 8), "navy").save(tmp_path / "plate.png")
    source = tmp_path / "html.md"
    source.write_text(markup, encoding="utf-8")
    compiler = Compiler()
    result = compiler.compile_file(source, source.with_suffix(".docx"))
    return compiler, source, result, Document(BytesIO(result.output_bytes))


def test_mixed_html_keeps_native_text_picture_order_and_alt(tmp_path):
    compiler, source, result, doc = _compile_html(
        tmp_path, '<div>Keep before<img src="plate.png" alt="A &amp; B">Keep after</div>'
    )
    assert not result.diagnostics
    assert len(doc.inline_shapes) == 1
    children = doc.paragraphs[0]._p
    runs = [
        ("image" if run._r.find(f".//{qn('w:drawing')}") is not None else "text", run.text)
        for run in doc.paragraphs[0].runs
    ]
    assert runs == [("text", "Keep before"), ("image", ""), ("text", "Keep after")]
    assert children.find(f".//{qn('wp:docPr')}").get("descr") == "A & B"
    assert compiler.verify(source, result.output_bytes).ok
    doc.paragraphs[0].runs[0].text = "Edited before"
    edited = BytesIO()
    doc.save(edited)
    assert not compiler.verify(source, edited.getvalue()).ok


@pytest.mark.parametrize("quote", ['"', "'", ""])
@pytest.mark.parametrize("escaped", [False, True])
def test_html_image_query_ampersands_keep_authored_url_and_surrounding_text(quote, escaped):
    url = "https://example.com/বাংলা%20ছবি.png?label=চিত্র&version=$raw$#অংশ"
    authored = url.replace("&", "&amp;") if escaped else url
    markup = f"<div>Before<img src={quote}{authored}{quote} alt=Plate>After</div>"
    result = Compiler().parse_string(markup)
    assert not result.diagnostics
    nodes = list(iter_nodes(result.document))
    assert [node.src for node in nodes if isinstance(node, Image)] == [url]
    assert [node.text for node in nodes if isinstance(node, Text)] == ["Before", "After"]


@pytest.mark.parametrize(
    "markup",
    [
        '<div>Before<img src="plate.png" alt="unfinished></div>',
        "<div>Before<img src='plate.png' alt='unfinished></div>",
        '<div>Before<img src="plate.png" alt="unfinished><p>Keep after</p></div>',
        '<div>Before<img src="plate.png" alt=unfinished',
    ],
)
def test_html_image_unterminated_attribute_keeps_entire_fragment_visible(monkeypatch, markup):
    def forbidden(*args, **kwargs):
        pytest.fail("Malformed authored tags must not reach an HTML recovery parser")

    monkeypatch.setattr("lxml.html.fragment_fromstring", forbidden)
    result = Compiler().parse_string(markup)
    assert [item.code for item in result.diagnostics] == ["PARSE355"]
    assert [node.text for node in iter_nodes(result.document) if isinstance(node, Text)] == [markup]


def test_html_image_complete_quoted_attribute_keeps_literal_tag_delimiters():
    markup = '<div>Before<img src="plate.png" alt="Literal <tag> >">After</div>'
    result = Compiler().parse_string(markup)
    assert not result.diagnostics
    images = [node for node in iter_nodes(result.document) if isinstance(node, Image)]
    assert [(node.src, node.alt) for node in images] == [("plate.png", "Literal <tag> >")]


def test_html_figure_paragraphs_keep_formatting_links_and_source_lines(tmp_path):
    markdown = (
        "# Before\n\n<div>\n<p><strong>Bold</strong> <em>Italic</em> <code>x &lt; y</code></p>\n"
        '<figure><a href="https://example.com"><img src="plate.png" alt="Plate"></a>\n'
        "<figcaption>Visible caption</figcaption></figure>\n<p>After</p></div>\n"
    )
    compiler, source, result, doc = _compile_html(tmp_path, markdown)
    assert not result.diagnostics
    assert [p.text for p in doc.paragraphs] == [
        "Before",
        "Bold Italic x < y",
        "",
        "Visible caption",
        "After",
    ]
    assert any(run.text == "Bold" and run.bold for run in doc.paragraphs[1].runs)
    assert any(run.text == "Italic" and run.italic for run in doc.paragraphs[1].runs)
    assert doc.paragraphs[2].hyperlinks[0].url == "https://example.com"
    picture = next(
        node for node in iter_nodes(compiler.parse_file(source).document) if isinstance(node, Image)
    )
    assert picture.alt == "Plate" and picture.source.line == 5
    assert compiler.verify(source, result.output_bytes).ok


def test_transparent_html_anchor_keeps_block_boundaries_and_images(tmp_path):
    compiler, source, result, doc = _compile_html(
        tmp_path,
        '<div>Before<a href="https://example.com"><p>Linked '
        '<img src="plate.png" alt="Plate"> caption</p></a>After</div>',
    )
    assert not result.diagnostics
    assert [p.text for p in doc.paragraphs] == ["Before", "Linked  caption", "After"]
    assert {link.url for link in doc.paragraphs[1].hyperlinks} == {"https://example.com"}
    assert len(doc._element.xpath(".//wp:inline")) == 1
    assert compiler.verify(source, result.output_bytes).ok


@pytest.mark.parametrize(
    "unsupported", ["<video>Keep media</video>", '<a href="javascript:bad">Keep link</a>']
)
def test_unsupported_mixed_html_preserves_entire_source_with_location(tmp_path, unsupported):
    markup = '<div>Keep before<img src="plate.png">' + unsupported + "Keep after</div>"
    compiler, source, result, doc = _compile_html(tmp_path, "# Before\n\n" + markup)
    assert not doc.inline_shapes
    assert doc.paragraphs[-1].text.strip() == markup
    (diagnostic,) = result.diagnostics
    assert (diagnostic.code, diagnostic.severity, diagnostic.source_file, diagnostic.line) == (
        "PARSE355",
        "warning",
        str(source),
        3,
    )
    assert diagnostic.remediation
    assert compiler.verify(source, result.output_bytes).ok
