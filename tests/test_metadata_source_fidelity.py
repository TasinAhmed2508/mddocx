from io import BytesIO

from docx import Document
import pytest

from mddocx import Compiler, MetadataConfig, sanitize_markdown_metadata
from mddocx.ast.block import CodeBlock, Heading
from mddocx.ast.base import iter_nodes


@pytest.mark.parametrize("policy", ["auto", "strip"])
@pytest.mark.parametrize("marker", ["```", "`````", "~~~", "~~~~~"])
@pytest.mark.parametrize("container", ["body", "quote", "list"])
def test_metadata_inside_native_code_fences_is_never_boundary_prose(policy, marker, container):
    literal = "Keep before\n" + marker + "not-a-close\nconversation_id: literal-example\nKeep after"
    if len(marker) > 3:
        literal += "\n" + marker[0] * 3
    text = marker + "text\n" + literal + "\n" + marker + "\n"
    if container == "quote":
        text = "".join("> " + line for line in text.splitlines(keepends=True))
    elif container == "list":
        first, *rest = text.splitlines(keepends=True)
        text = "- " + first + "".join("  " + line for line in rest)
    result = sanitize_markdown_metadata(text, MetadataConfig(ai_export=policy))
    assert result.markdown == text
    assert not result.report.changed
    codes = [
        node
        for node in iter_nodes(Compiler().parse_string(result.markdown).document)
        if isinstance(node, CodeBlock)
    ]
    assert [node.code for node in codes] == [literal]


@pytest.mark.parametrize("indent", ["    ", "\t"])
def test_indented_metadata_examples_are_preserved(indent):
    text = indent + "conversation_id: literal-example\n" + indent + "model: sample\n"
    assert sanitize_markdown_metadata(text, MetadataConfig(ai_export="strip")).markdown == text


@pytest.mark.parametrize(
    "text",
    [
        "An example is `<!-- Exported from ChatGPT -->` in code.\n",
        "An example is ``<!-- Exported from ChatGPT --> ` extra`` in code.\n",
        "> An example is `<!-- Exported from ChatGPT -->` in code.\n",
        "- An example is `<!-- Exported from ChatGPT -->` in code.\n",
        "An example is ``<!-- Exported from\nChatGPT -->`` in code.\n",
    ],
)
def test_inline_code_metadata_comments_are_literal_under_both_cleanup_policies(text):
    for policy in ("auto", "strip"):
        result = sanitize_markdown_metadata(text, MetadataConfig(ai_export=policy))
        assert result.markdown == text
        assert not result.report.changed


def test_only_actual_comment_is_removed_when_code_contains_identical_comment():
    comment = "<!-- Exported from ChatGPT -->"
    source = f"Keep `{comment}` then {comment} visible.\n"
    result = sanitize_markdown_metadata(source)
    assert result.markdown == f"Keep `{comment}` then  visible.\n"
    assert result.report.changed


@pytest.mark.parametrize(
    "comment",
    [
        "<!-- Exported from ChatGPT -->",
        "<!-- conversation_id: private -->",
        "<!--\nconversation_id: private\nmodel: example\n-->",
    ],
)
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_metadata_comment_cleanup_preserves_surrounding_prose_and_line_positions(
    tmp_path, comment, newline
):
    comment = comment.replace("\n", newline)
    source = f"Before {comment} after.{newline}{newline}# Following{newline}"
    result = sanitize_markdown_metadata(source)
    assert "Before " in result.markdown and " after." in result.markdown
    assert "private" not in result.markdown and "ChatGPT" not in result.markdown
    assert result.markdown.count(newline) == source.count(newline)
    parsed = Compiler().parse_string(result.markdown).document
    heading = next(node for node in parsed.children if isinstance(node, Heading))
    assert heading.source.line == source.splitlines().index("# Following") + 1
    path = tmp_path / "comment.md"
    path.write_text(source, encoding="utf-8", newline="")
    compiler = Compiler()
    output = compiler.compile_file(path, path.with_suffix(".docx"))
    text = "\n".join(
        paragraph.text for paragraph in Document(BytesIO(output.output_bytes)).paragraphs
    )
    assert text.index("Before") < text.index("after.") < text.index("Following")
    assert compiler.verify(path, output.output_bytes).ok


def test_authored_metadata_heading_with_only_a_fenced_example_is_preserved():
    source = (
        "# Metadata\n\n```text\nconversation_id: literal-example\n```\n\nAuthored explanation.\n"
    )
    assert sanitize_markdown_metadata(source).markdown == source


def test_real_boundary_metadata_and_structured_export_cleanup_still_work():
    source = (
        "conversation_id: private\nmodel: `example-model`\n\n"
        "```json\nExported from ChatGPT\nconversation_id: private\n```\n\n# Body\nKeep me.\n"
    )
    result = sanitize_markdown_metadata(source)
    assert "private" not in result.markdown and "example-model" not in result.markdown
    assert "Exported from" not in result.markdown
    assert "# Body\nKeep me." in result.markdown
    assert result.report.detected_export_metadata and result.report.changed


def test_unclosed_metadata_comment_is_not_allowed_to_delete_following_content():
    source = "Keep before <!-- Exported from ChatGPT\nKeep after\n"
    # There is no actual closed HTML comment for the comment-cleanup pass.
    assert sanitize_markdown_metadata(source).markdown == source


@pytest.mark.parametrize(
    "source",
    [
        r"Keep \<!-- Exported from ChatGPT --> as literal syntax." + "\n",
        "Before ![Alt <!-- Exported from ChatGPT -->](plate.png) After.\n",
        "Before [Link](<https://example.com/<!--Exported-from-ChatGPT-->>) After.\n",
        '<img src="plate.png" alt="<!-- Exported from ChatGPT -->">\n',
    ],
)
def test_literal_comment_syntax_in_markdown_never_becomes_a_source_comment(source):
    assert sanitize_markdown_metadata(source).markdown == source


@pytest.mark.parametrize(
    "source,expected",
    [
        ("<!-- Generated by AI -->", ""),
        ("# Body\n\n<!-- Generated by AI -->", "# Body\n\n"),
        ("Before <!-- Generated by AI -->", "Before "),
        ("<!--\nGenerated by AI\n-->", "\n\n"),
        ("# Body\n\n<!--\nGenerated by AI\n-->", "# Body\n\n\n\n"),
        ("Before <!--\nGenerated by AI\n-->After", "Before \n\nAfter"),
    ],
)
def test_metadata_comment_at_eof_preserves_empty_final_physical_line(source, expected):
    result = sanitize_markdown_metadata(source)
    assert result.markdown == expected
    assert result.report.changed
    assert result.markdown.count("\n") == source.count("\n")


@pytest.mark.parametrize(
    "source,expected",
    [
        ("> Before <!--\n> Exported from ChatGPT\n> --> after.\n", "> Before \n> \n>  after.\n"),
        ("- Before <!--\n  Exported from ChatGPT\n  --> after.\n", "- Before \n  \n   after.\n"),
    ],
)
def test_multiline_comment_removal_preserves_markdown_container_prefixes(source, expected):
    result = sanitize_markdown_metadata(source)
    assert result.markdown == expected
    assert result.markdown.count("\n") == source.count("\n")
