import json

import pytest

from mddocx.cli import main
from mddocx.linkcheck import collect_links


@pytest.mark.parametrize(
    "unrelated",
    [
        "~~~chart\ninvalid\n~~~",
        "~~~data-table\ninvalid\n~~~",
        "~~~chart\ny_axis: {min: invalid}\n~~~",
        "---\ninvalid: [\n---",
    ],
)
def test_link_collection_does_not_validate_conversion_declarations(tmp_path, capsys, unrelated):
    markdown = unrelated + "\n\n[Guide][ref]\n\n[ref]: https://example.test/a(b)\n"
    assert collect_links(markdown) == ["https://example.test/a(b)"]
    source = tmp_path / "links.md"
    source.write_text(markdown, encoding="utf-8")
    assert main(["link-check", str(source), "--offline", "--json"]) == 0
    captured = capsys.readouterr()
    assert not captured.err
    assert [(item["url"], item["status"]) for item in json.loads(captured.out)] == [
        ("https://example.test/a(b)", "skipped")
    ]


def test_link_collection_keeps_extension_table_note_and_html_links_without_images():
    source = (
        "Term\n: [Definition](https://example.test/definition)\n\n"
        "| Item | Link |\n| --- | --- |\n"
        "| A | [Table](https://example.test/table) |\n\n"
        "Body[^n]\n\n[^n]: [Note](https://example.test/note)\n\n"
        '<div><a href=" https://example.test/picture "><img src="tile.png" alt="Tile"></a></div>\n\n'
        '<!-- <a href="https://example.test/comment">inert</a> -->\n\n'
        "`[Inline code](https://example.test/code)`\n\n"
        "~~~text\n[Block code](https://example.test/fenced)\n~~~\n\n"
        "![Image](https://example.test/image.png)\n"
    )
    assert collect_links(source) == [
        "https://example.test/definition",
        "https://example.test/table",
        "https://example.test/picture",
        "https://example.test/note",
    ]
