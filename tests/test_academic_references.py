from __future__ import annotations

from http.client import InvalidURL
import json

import pytest

from mddocx.bibliography import BibliographyDatabase, BibliographyEntry, canonical_doi
from mddocx.linkcheck import LinkChecker, collect_links, results_json


def test_doi_normalization_and_invalid_values():
    expected = "https://doi.org/10.1000/xyz"
    assert canonical_doi("10.1000/xyz") == expected
    assert canonical_doi("doi:10.1000/xyz.") == expected
    assert canonical_doi("https://doi.org/10.1000/xyz") == expected
    assert canonical_doi("not a doi") == ""


def test_numeric_citations_follow_first_citation_order_and_filter_entries():
    database = BibliographyDatabase(
        {
            "a": BibliographyEntry("a", "Alpha", ["Able, A"], "2020"),
            "b": BibliographyEntry("b", "Beta", ["Baker, B"], "2021"),
        }
    )
    assert database.cite(["b"], "ieee") == "[1]"
    assert database.cite(["a", "b"], "ieee") == "[2, 1]"
    assert [key for key, _ in database.formatted_segments("ieee", ["b"])] == ["b"]


def test_bibliography_segments_make_doi_hyperlink_ready():
    database = BibliographyDatabase(
        {
            "paper": BibliographyEntry(
                "paper", "A paper", ["Doe, Jane"], "2024", doi="doi:10.1/no"
            ),
            "valid": BibliographyEntry("valid", "Valid", ["Doe, Jane"], "2024", doi="10.1000/xyz"),
        }
    )
    _, segments = database.formatted_segments("apa", ["valid"])[0]
    assert segments[-1].href == "https://doi.org/10.1000/xyz"
    assert any("CITE204" in item for item in database.diagnostics)


def test_link_collection_excludes_markdown_images_and_includes_bibliography():
    database = BibliographyDatabase({"r": BibliographyEntry("r", doi="10.1000/ref")})
    markdown = (
        "[paper](https://example.test/p) ![plot](https://example.test/i.png) <https://x.test>"
    )
    assert collect_links(markdown, database) == [
        "https://example.test/p",
        "https://x.test",
        "https://doi.org/10.1000/ref",
    ]


def test_link_collection_uses_markdown_destinations_without_fetching_resources(monkeypatch):
    def no_network(*args, **kwargs):
        pytest.fail("Collecting links must not fetch resources")

    monkeypatch.setattr("urllib.request.urlopen", no_network)
    source = (
        "[Guide][docs] [Nested](https://example.test/a(b))\n\n"
        "[docs]: https://example.test/docs\n\n"
        "![Image][picture]\n\n[picture]: https://example.test/picture.png\n\n"
        "```text\n[Code](https://example.test/code)\n```\n"
    )
    assert collect_links(source) == ["https://example.test/docs", "https://example.test/a(b)"]
    assert [item.status for item in LinkChecker(offline=True).check_all(collect_links(source))] == [
        "skipped",
        "skipped",
    ]


def test_link_checker_offline_and_json_output():
    result = LinkChecker(offline=True).check("https://example.test")
    assert result.status == "skipped"
    assert json.loads(results_json([result]))[0]["broken"] is False


def test_malformed_link_is_confirmed_broken():
    result = LinkChecker().check("ftp://example.test")
    assert result.status == "malformed"
    assert result.broken


@pytest.mark.parametrize("offline", [False, True])
@pytest.mark.parametrize(
    "url",
    [
        "https://[bad",
        "https://example.test:notaport",
        "https://example.test:70000",
        "https://",
        "http://exa mple.test/report",
        "https://example.test/a\nb",
        "https://example.test/\x00",
    ],
)
def test_invalid_link_never_requests_network_or_aborts_neighbor_checks(monkeypatch, offline, url):
    import mddocx.linkcheck as linkcheck

    calls = []

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def geturl(self):
            return "https://example.test/good"

    def request(req, **_):
        calls.append(req.full_url)
        assert req.full_url == "https://example.test/good"
        return Response()

    monkeypatch.setattr(linkcheck, "urlopen", request)
    checker = LinkChecker(offline=offline, concurrency=2)
    results = checker.check_all([url, "https://example.test/good", url])
    assert len(results) == 2
    assert results[0].status == "malformed" and results[0].broken
    assert results[1].status == ("skipped" if offline else "reachable")
    assert checker.check(url) is results[0]
    assert calls == ([] if offline else ["https://example.test/good"])
    assert json.loads(results_json(results))[0]["broken"] is True


@pytest.mark.parametrize("error_type", [ValueError, InvalidURL])
def test_link_transport_url_rejection_becomes_a_malformed_result(monkeypatch, error_type):
    import mddocx.linkcheck as linkcheck

    def reject(*args, **kwargs):
        raise error_type("Invalid authored destination")

    monkeypatch.setattr(linkcheck, "urlopen", reject)
    result = LinkChecker().check("https://example.test/report")
    assert result.status == "malformed" and result.broken


@pytest.mark.parametrize("strict", [False, True])
def test_link_check_cli_reports_bad_url_and_keeps_neighbors(tmp_path, capsys, strict):
    from mddocx.cli import main

    source = tmp_path / "links.md"
    source.write_text("[Bad](https://[bad) and [Good](https://example.test/good)", encoding="utf-8")
    args = ["link-check", str(source), "--offline", "--json"]
    if strict:
        args.append("--strict")
    assert main(args) == (3 if strict else 0)
    captured = capsys.readouterr()
    assert captured.err == ""
    results = json.loads(captured.out)
    assert [(item["status"], item["broken"]) for item in results] == [
        ("malformed", True),
        ("skipped", False),
    ]


def test_local_csl_style_changes_citation_and_bibliography_rendering(tmp_path):
    style = tmp_path / "custom.csl"
    style.write_text(
        '<style xmlns="http://purl.org/net/xbiblio/csl" version="1.0" class="in-text">'
        "<info><title>Laboratory Style</title><id>https://example.test/lab</id>"
        "<updated>2026-01-01T00:00:00+00:00</updated></info>"
        '<citation><layout prefix="CITE[" suffix="]"><text variable="title" '
        'text-case="uppercase"/></layout></citation>'
        '<bibliography><layout prefix="CUSTOM: "><text variable="title" '
        'text-case="uppercase"/></layout></bibliography></style>',
        encoding="utf-8",
    )
    database = BibliographyDatabase({"paper": BibliographyEntry("paper", "Novel result")})
    selected = database.resolve_style("apa", style)
    assert selected == "csl-local"
    assert database.cite(["paper"], selected) == "CITE[NOVEL RESULT]"
    assert database.formatted_entries(selected, ["paper"]) == [("paper", "CUSTOM: NOVEL RESULT")]
    assert database.diagnostics == []


def test_unsupported_local_csl_style_emits_diagnostic(tmp_path):
    style = tmp_path / "custom.csl"
    style.write_text("<not-a-style />", encoding="utf-8")
    database = BibliographyDatabase()
    assert database.resolve_style("apa", style) == "apa"
    assert any("CITE205" in message for message in database.diagnostics)


def test_custom_csl_honors_explicit_locale(tmp_path):
    style = tmp_path / "terms.csl"
    style.write_text(
        '<style xmlns="http://purl.org/net/xbiblio/csl" version="1.0" default-locale="en-US">'
        "<info><title>Terms</title><id>urn:example:terms</id></info>"
        '<citation><layout><text term="and"/></layout></citation></style>',
        encoding="utf-8",
    )
    database = BibliographyDatabase({"paper": BibliographyEntry("paper", "Paper")})
    assert database.resolve_style("apa", style, locale="de-DE") == "csl-local"
    assert database.cite(["paper"], "csl-local") == "und"
