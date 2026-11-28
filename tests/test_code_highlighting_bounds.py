from docx.oxml.ns import qn
from lxml import etree
import pytest

from mddocx import Compiler, MarkdownWord, RenderConfig
from mddocx.ast.base import iter_nodes
from mddocx.ast.block import CodeBlock
from mddocx.attributes import parse_line_spec
from mddocx.config import CacheConfig
from mddocx.ooxml.package import read_parts


@pytest.mark.parametrize("attribute", ["highlight", "hl_lines"])
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1-1000000000000", (1, 2)),
        ("1000000000000-1", (1, 2)),
        ("2-1000000000000,1,2", (1, 2)),
        ("1000000000000-1000000000001", ()),
        ("1000000000000,invalid,2", (2,)),
        ("0-0", (1,)),
        ("1-" + "9" * 1000, (1, 2)),
    ],
)
def test_fence_highlighting_only_expands_existing_lines(tmp_path, attribute, value, expected):
    source = tmp_path / "report.md"
    source.write_text(f'```text {{{attribute}="{value}"}}\nfirst\nsecond\n```', encoding="utf-8")
    compiler = Compiler()
    document = compiler.parse_file(source).document
    block = next(node for node in iter_nodes(document) if isinstance(node, CodeBlock))
    assert block.highlight_lines == expected
    output = compiler.compile_file(source, source.with_suffix(".docx"))
    root = etree.fromstring(read_parts(output.output_bytes)["word/document.xml"])
    paragraphs = list(root.iter(qn("w:p")))
    assert ["".join(p.itertext()) for p in paragraphs] == ["first", "second"]
    for line, paragraph in enumerate(paragraphs, 1):
        shading = paragraph.find("./" + qn("w:pPr") + "/" + qn("w:shd"))
        assert shading.get(qn("w:fill")) == ("FFF2CC" if line in expected else "F3F3F3")
    assert compiler.verify(source, output.output_bytes).ok


def test_line_spec_keeps_existing_unbounded_helper_behavior_when_no_block_is_given():
    assert parse_line_spec("4-2;0,invalid,2") == (1, 2, 3, 4)


def test_ast_round_trip_preserves_tuple_fields_without_changing_list_fields():
    from mddocx.ast.base import Document
    from mddocx.ast.block import ChartBlock, DataTableBlock
    from mddocx.ast.codec import document_from_json, document_to_json

    original = Document(
        children=[
            CodeBlock(code="first\nsecond", highlight_lines=(1, 2)),
            ChartBlock(series_fields=("Sales", "Costs"), secondary_series=("Costs",)),
            DataTableBlock(columns=("Name", "Value")),
        ],
        metadata={"labels": ["a", "b"]},
    )
    assert document_from_json(document_to_json(original)) == original


def test_ast_cache_rebuilds_pre_bounded_highlighting_entries(tmp_path, monkeypatch):
    import mddocx.cache as cache_module
    from mddocx.ast.codec import AST_SCHEMA_NAME, AST_SCHEMA_VERSION
    from mddocx.parser import MarkdownParser

    source = tmp_path / "report.md"
    markdown = '```text {highlight="1-100000"}\nfirst\nsecond\n```'
    source.write_text(markdown, encoding="utf-8")
    stored_markdown = source.read_bytes().decode("utf-8")
    config = RenderConfig(cache=CacheConfig(ast_enabled=True, directory=tmp_path / "cache"))
    old_ast = MarkdownParser().parse(markdown, source_file=str(source))
    old_ast.children[0].highlight_lines = tuple(range(1, 100001))
    with monkeypatch.context() as legacy:
        legacy.setattr(
            cache_module, "_AST_CACHE_SCHEMA", f"{AST_SCHEMA_NAME}-v{AST_SCHEMA_VERSION}-parser12"
        )
        cache = cache_module.AstCache(config.cache, tmp_path)
        cache.save(cache.key(stored_markdown, str(source)), old_ast)
    renderer = MarkdownWord(config)
    output = source.with_suffix(".docx")
    renderer.render_file(source, output)
    assert not renderer.last_stats.ast_cache_hit
    assert Compiler(config).verify(source, output).ok
    cache = cache_module.AstCache(config.cache, tmp_path)
    cached = cache.load(cache.key(stored_markdown, str(source)))
    assert cached.children[0].highlight_lines == (1, 2)
    original = output.read_bytes()
    renderer.render_file(source, output)
    assert renderer.last_stats.ast_cache_hit
    assert output.read_bytes() == original
