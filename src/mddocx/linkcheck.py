from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from html.parser import HTMLParser
from http.client import InvalidURL
import json
import re
import socket
from typing import Iterable, Literal
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from mddocx.bibliography import BibliographyDatabase, canonical_doi
from mddocx.parser import MarkdownParser
from mddocx.parser.compatibility import extract_footnote_definitions

LinkStatus = Literal[
    "reachable", "redirected", "unverified", "missing", "timeout", "malformed", "skipped"
]


@dataclass(slots=True, frozen=True)
class LinkCheckResult:
    url: str
    status: LinkStatus
    status_code: int | None = None
    final_url: str | None = None
    detail: str = ""

    @property
    def broken(self) -> bool:
        return self.status in {"missing", "malformed"}


def collect_links(markdown: str, bibliography: BibliographyDatabase | None = None) -> list[str]:
    parser = MarkdownParser()
    # Check authored URLs before percent-encoding can conceal malformed destinations.
    parser.md.normalizeLink = lambda href: href
    found = []

    def add(href):
        if href and href.startswith(("http://", "https://")) and parser.md.validateLink(href):
            found.append(href)

    class HTMLLinks(HTMLParser):
        def handle_starttag(self, tag, attrs):
            if tag == "a":
                add((dict(attrs).get("href") or "").strip())

    html = HTMLLinks()
    environment = {}

    def inline(text):
        children = []
        parser.md.inline.parse(text, parser.md, environment, children)
        collect(children)

    def collect(tokens):
        for token in tokens:
            if token.type == "link_open":
                add(token.attrGet("href"))
            elif token.type in {"html_inline", "html_block", "mddocx_html_table"}:
                html.feed(token.content)
            elif token.type == "mddocx_definition":
                for _, term, definition in token.meta["pairs"]:
                    inline(term)
                    inline(definition)
            elif token.type == "mddocx_table":
                for _, cells in token.meta["rows"]:
                    for cell in cells:
                        inline(cell)
            if token.children and token.type != "image":
                collect(token.children)

    # Resolve Markdown references without interpreting conversion-specific declarations.
    body, notes = extract_footnote_definitions(markdown)
    collect(parser.md.parse(body, environment))
    for note, _ in notes.values():
        collect(parser.md.parse(note, environment))
    found += [
        m.group(0) for m in re.finditer(r"(?<![\w/])(10\.\d{4,9}/[^\s\])}>]+)", markdown, re.I)
    ]
    if bibliography:
        for entry in bibliography.entries.values():
            target = canonical_doi(entry.doi) or entry.url.strip()
            if target:
                found.append(target)
    return list(dict.fromkeys(canonical_doi(value) or value for value in found))


class LinkChecker:
    def __init__(
        self,
        timeout: float = 8.0,
        offline: bool = False,
        user_agent: str = "mddocx-link-check/1.3",
        concurrency: int = 8,
    ):
        self.timeout, self.offline, self.user_agent = timeout, offline, user_agent
        self.concurrency = max(1, min(concurrency, 32))
        self._cache: dict[str, LinkCheckResult] = {}

    def check(self, url: str) -> LinkCheckResult:
        if url in self._cache:
            return self._cache[url]
        try:
            parsed = urlparse(url)
            _ = parsed.port  # Validate port syntax and range before network access.
            valid = (
                parsed.scheme in {"http", "https"}
                and bool(parsed.hostname)
                and not any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in url)
            )
        except ValueError:
            valid = False
        if not valid:
            result = LinkCheckResult(url, "malformed", detail="Expected a valid HTTP(S) URL")
        elif self.offline:
            result = LinkCheckResult(url, "skipped", detail="Offline mode")
        else:
            result = self._request(url)
        self._cache[url] = result
        return result

    def _request(self, url: str) -> LinkCheckResult:
        try:
            request = Request(
                url, method="GET", headers={"User-Agent": self.user_agent, "Range": "bytes=0-0"}
            )
            with urlopen(request, timeout=self.timeout) as response:
                code, final = response.status, response.geturl()
                return LinkCheckResult(
                    url, "redirected" if final != url else "reachable", code, final
                )
        except (InvalidURL, ValueError) as exc:
            return LinkCheckResult(url, "malformed", detail=str(exc))
        except HTTPError as exc:
            if exc.code in {401, 403, 429}:
                return LinkCheckResult(url, "unverified", exc.code, exc.geturl(), str(exc.reason))
            status: LinkStatus = "missing" if exc.code in {404, 410} else "unverified"
            return LinkCheckResult(url, status, exc.code, exc.geturl(), str(exc.reason))
        except (TimeoutError, socket.timeout):
            return LinkCheckResult(url, "timeout", detail="Request timed out")
        except (URLError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            status: LinkStatus = (
                "timeout" if isinstance(reason, (TimeoutError, socket.timeout)) else "unverified"
            )
            return LinkCheckResult(url, status, detail=str(reason))

    def check_all(self, urls: Iterable[str]) -> list[LinkCheckResult]:
        unique = list(dict.fromkeys(urls))
        if self.offline or len(unique) < 2:
            return [self.check(url) for url in unique]
        with ThreadPoolExecutor(max_workers=self.concurrency) as executor:
            return list(executor.map(self.check, unique))


def results_json(results: Iterable[LinkCheckResult]) -> str:
    return json.dumps([asdict(result) | {"broken": result.broken} for result in results], indent=2)


def results_text(results: Iterable[LinkCheckResult]) -> str:
    return "\n".join(f"{result.status.upper():10} {result.url}" for result in results)
