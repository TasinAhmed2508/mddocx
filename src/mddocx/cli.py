from __future__ import annotations

import argparse
from dataclasses import replace
import json as jsonlib
from pathlib import Path
import sys
import traceback

from . import __version__
from .api import MarkdownWord
from .batch import collect_markdown_inputs, render_many
from .compiler import Compiler
from .config import (
    DEFAULT_BENGALI_FONT,
    CacheConfig,
    CompilationLimits,
    FontConfig,
    FooterConfig,
    HeaderConfig,
    MermaidConfig,
    PageConfig,
    PerformanceConfig,
    PluginConfig,
    RenderConfig,
    ReproducibilityConfig,
    ResourcePolicy,
    TableConfig,
    TOCConfig,
    ValidationConfig,
    NotesConfig,
    CitationConfig,
    ReferenceConfig,
    HeadingNumberingConfig,
    TitlePageConfig,
    AbstractConfig,
    CodeConfig,
    CommentConfig,
    MetadataConfig,
    MathFailurePolicy,
)
from .diagnostics import Diagnostic, DiagnosticReporter, MddocxError
from .dependencies import configuration_dependencies
from .data import load_tabular_data
from .styles import THEMES
from .inspection import inspect_docx
from .doctor import conflicting_distributions, install_conflict_message, run_doctor
from .accessibility import audit_docx_accessibility
from .benchmark import run_performance_gate
from .api_stability import get_public_api_manifest
from .template_inspection import inspect_template
from .project import (
    build_project,
    compile_project,
    init_project,
    load_project,
    project_info,
    watch_project,
    ProjectWatchEvent,
)
from .visual_qa import (
    VisualQAUnavailable,
    compare_visual_pages,
    render_docx_pages,
    update_visual_baseline,
)
from .interactive import run_shell
from .interactive.history import add_recent, load_recent
from .interactive.opening import open_path
from .metadata import sanitize_markdown_metadata
from .source import acquire_markdown_source
from .output import atomic_write_bytes, validate_output_path
from .math.preflight import inspect_math_file
from .bibliography import BibliographyDatabase
from .linkcheck import LinkChecker, collect_links, results_json, results_text


def _add_citation_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--bibliography", type=Path, help="BibTeX or CSL-JSON bibliography file")
    p.add_argument(
        "--citation-style",
        choices=["author-year", "apa", "ieee", "numeric", "chicago-author-date"],
        default="apa",
    )
    p.add_argument("--citation-style-file", type=Path, help="Use a local CSL style file")
    p.add_argument(
        "--bibliography-include",
        choices=["cited", "all"],
        default="cited",
        help="Include only cited works (default) or all bibliography entries",
    )
    p.add_argument(
        "--auto-bibliography",
        action="store_true",
        help="Append a bibliography when citations are present",
    )


def _add_header_footer_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--header", help="Header text")
    p.add_argument("--footer", help="Footer text")
    p.add_argument("--page-numbers", action="store_true", help="Insert PAGE field in the footer")
    p.add_argument("--num-pages", action="store_true", help="Insert NUMPAGES field in the footer")
    p.add_argument("--page-x-of-y", action="store_true", help="Render Page X of Y in the footer")
    p.add_argument(
        "--different-first-page",
        action="store_true",
        help="Enable separate first-page header/footer",
    )
    p.add_argument(
        "--different-odd-even", action="store_true", help="Enable separate even-page header/footer"
    )
    p.add_argument("--first-header", help="First-page header field template")
    p.add_argument("--even-header", help="Even-page header field template")
    p.add_argument("--first-footer", help="First-page footer field template")
    p.add_argument("--even-footer", help="Even-page footer field template")


def _header_footer_config(args: argparse.Namespace) -> tuple[HeaderConfig, FooterConfig]:
    return (
        HeaderConfig(
            enabled=bool(args.header),
            text=args.header,
            different_first_page=args.different_first_page,
            different_odd_even=args.different_odd_even,
            first_page_text=args.first_header,
            even_page_text=args.even_header,
        ),
        FooterConfig(
            enabled=bool(args.footer) or args.page_numbers or args.num_pages or args.page_x_of_y,
            text=args.footer,
            page_number=args.page_numbers,
            num_pages=args.num_pages,
            page_x_of_y=args.page_x_of_y,
            different_first_page=args.different_first_page,
            different_odd_even=args.different_odd_even,
            first_page_text=args.first_footer,
            even_page_text=args.even_footer,
        ),
    )


def _add_front_matter_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--title")
    p.add_argument("--author")
    p.add_argument("--title-page", action="store_true", help="Use a professional title page")
    p.add_argument("--subtitle")
    p.add_argument("--organization")
    p.add_argument("--abstract", dest="abstract_text")
    p.add_argument(
        "--keyword", action="append", default=[], help="Document keyword; may be repeated"
    )


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mddocx",
        description="Compile Markdown into native editable Microsoft Word DOCX.",
        epilog="Interactive: mddocx shell | Project: mddocx build/watch/project | QA: mddocx inspect/doctor/accessibility",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("input", nargs="+", type=Path)
    p.add_argument("-o", "--output", type=Path)
    p.add_argument(
        "--json", action="store_true", help="Emit one machine-readable conversion result"
    )
    p.add_argument(
        "--output-dir", type=Path, help="Batch output directory; enables multi-input conversion"
    )
    p.add_argument(
        "--recursive",
        action="store_true",
        help="Recursively include .md files from input directories",
    )
    p.add_argument(
        "--fail-fast", action="store_true", help="Stop batch conversion after the first failure"
    )
    p.add_argument("--jobs", type=int, default=1, help="Number of concurrent batch conversions")
    p.add_argument(
        "--recover", action="store_true", help="Write annotated output for recoverable blocks"
    )
    p.add_argument("--check", action="store_true", help="Parse and validate without writing DOCX")
    p.add_argument("--theme", choices=sorted(THEMES), default="default")
    p.add_argument(
        "--template", type=Path, help="Use an existing DOCX/DOTX as the document template"
    )
    p.add_argument("--page-size", choices=["A4", "Letter"], default="A4")
    p.add_argument("--orientation", choices=["portrait", "landscape"], default="portrait")
    p.add_argument("--override-template-page-setup", action="store_true")
    _add_front_matter_arguments(p)
    p.add_argument(
        "--heading-numbering",
        action="store_true",
        help="Use native multilevel numbering for headings",
    )
    p.add_argument("--heading-numbering-depth", type=int, default=3)
    p.add_argument("--equation-numbering", choices=["document", "section"], default="document")
    p.add_argument("--caption-numbering", choices=["document", "section"], default="document")
    p.add_argument("--toc", action="store_true", help="Insert a native Word TOC field")
    _add_header_footer_arguments(p)
    p.add_argument(
        "--notes",
        choices=["footnote", "endnote"],
        default="footnote",
        help="Render Markdown notes as native Word footnotes or endnotes",
    )
    _add_citation_arguments(p)
    p.add_argument(
        "--no-crossrefs",
        action="store_true",
        help="Disable numbered caption/cross-reference features",
    )
    p.add_argument("--font", help="Body font")
    p.add_argument("--heading-font", help="Heading font")
    p.add_argument("--code-font", help="Code font")
    p.add_argument(
        "--code-line-numbers", action="store_true", help="Add editable line numbers to code blocks"
    )
    p.add_argument("--code-language-labels", action="store_true", help="Show code-language labels")
    p.add_argument(
        "--no-syntax-highlighting",
        action="store_true",
        help="Disable editable Pygments token highlighting",
    )
    p.add_argument(
        "--comment-author", default="mddocx", help="Author for CriticMarkup native Word comments"
    )
    p.add_argument("--comment-initials", default="MD", help="Initials for native Word comments")
    p.add_argument(
        "--bengali-font",
        help=(
            "Bangla script font. 'auto' uses the legacy SutonnyMJ font when installed and an "
            "installed Unicode Bangla font otherwise; 'none' disables the Bangla output pass"
        ),
    )
    p.add_argument("--east-asia-font", help="East Asian script font")
    p.add_argument("--complex-script-font", help="Arabic/Hebrew complex-script font")
    p.add_argument("--rtl", choices=["off", "auto", "force"], default="auto")
    p.add_argument(
        "--auto-landscape-tables",
        action="store_true",
        help="Place wide tables in landscape sections",
    )
    p.add_argument(
        "--no-mermaid",
        action="store_true",
        help="Keep Mermaid fences as editable code instead of rendering supported diagrams",
    )
    p.add_argument(
        "--mermaid-strict",
        action="store_true",
        help="Fail instead of falling back to code for unsupported Mermaid syntax",
    )
    p.add_argument(
        "--strict-math",
        action="store_true",
        help="Fail conversion when an equation cannot be rendered as native Word math",
    )
    p.add_argument(
        "--strict-images",
        action="store_true",
        help="Fail conversion when an image cannot be embedded",
    )
    remote_group = p.add_mutually_exclusive_group()
    remote_group.add_argument(
        "--allow-remote-resources",
        dest="allow_remote_resources",
        action="store_true",
        help="Allow bounded public HTTP(S) image downloads (default)",
    )
    remote_group.add_argument(
        "--block-remote-resources",
        dest="allow_remote_resources",
        action="store_false",
        help="Block remote image downloads with RESOURCE201",
    )
    p.set_defaults(allow_remote_resources=None)
    p.add_argument(
        "--allow-domain",
        action="append",
        default=[],
        help="Restrict remote image hosts; may be repeated",
    )
    p.add_argument(
        "--plugin",
        action="append",
        default=[],
        metavar="NAME",
        help="Load an explicitly named mddocx.extensions entry point",
    )
    p.add_argument(
        "--ast-cache",
        nargs="?",
        const=".mddocx-cache",
        metavar="DIR",
        help="Enable persistent normalized-AST cache",
    )
    p.add_argument("--max-input-bytes", type=int, default=20_000_000)
    p.add_argument(
        "--no-reproducible", action="store_true", help="Do not normalize DOCX ZIP metadata/order"
    )
    p.add_argument(
        "--no-validate-output", action="store_true", help="Skip generated DOCX package validation"
    )
    p.add_argument(
        "--diagnostics-json",
        nargs="?",
        const="-",
        metavar="PATH",
        help="Write diagnostics JSON (default: stdout)",
    )
    p.add_argument(
        "--diagnostics-sarif",
        nargs="?",
        const="-",
        metavar="PATH",
        help="Write SARIF 2.1.0 diagnostics (default: stdout)",
    )
    p.add_argument(
        "--profile",
        action="store_true",
        help="Print render timing, hash, cache and memory statistics as JSON",
    )
    p.add_argument(
        "--profile-memory", action="store_true", help="Track peak Python allocation memory"
    )
    p.add_argument(
        "--ai-metadata",
        choices=["auto", "strip", "keep"],
        default="auto",
        help="AI/chat export metadata handling: auto-strip high-confidence metadata (default), force strip, or keep",
    )
    p.add_argument(
        "--open",
        action="store_true",
        help="Open the generated DOCX with the operating-system default application",
    )
    p.add_argument(
        "--traceback",
        action="store_true",
        help="Print the full Python traceback when an unexpected internal error occurs",
    )
    return p


def _write_text_target(target: str | None, text: str) -> None:
    if not target:
        return
    if target == "-":
        print(text)
    else:
        atomic_write_bytes(Path(target).expanduser().resolve(), (text + "\n").encode("utf-8"))


def _config_from_args(args: argparse.Namespace) -> RenderConfig:
    header, footer = _header_footer_config(args)
    return RenderConfig(
        theme=args.theme,
        template=args.template,
        preserve_template_page_setup=not args.override_template_page_setup,
        page=PageConfig(size=args.page_size, orientation=args.orientation),
        title=args.title,
        author=args.author,
        title_page=TitlePageConfig(
            enabled=args.title_page or bool(args.subtitle) or bool(args.organization),
            subtitle=args.subtitle,
            organization=args.organization,
        ),
        abstract=AbstractConfig(text=args.abstract_text, keywords=tuple(args.keyword)),
        heading_numbering=HeadingNumberingConfig(
            enabled=args.heading_numbering, max_level=max(1, min(6, args.heading_numbering_depth))
        ),
        toc=TOCConfig(enabled=args.toc),
        header=header,
        footer=footer,
        code=CodeConfig(
            syntax_highlighting=not args.no_syntax_highlighting,
            line_numbers=args.code_line_numbers,
            show_language_label=args.code_language_labels,
        ),
        native_comments=CommentConfig(author=args.comment_author, initials=args.comment_initials),
        fonts=FontConfig(
            bengali=_bangla_font_choice(args.bengali_font),
            body=args.font,
            headings=args.heading_font,
            code=args.code_font,
            east_asia=args.east_asia_font,
            complex_script=args.complex_script_font,
        ),
        rtl=args.rtl,
        table=TableConfig(auto_landscape=args.auto_landscape_tables),
        mermaid=MermaidConfig(
            enabled=not args.no_mermaid, fallback="error" if args.mermaid_strict else "code"
        ),
        math_failure=MathFailurePolicy(mode="error" if args.strict_math else "warning"),
        resources=ResourcePolicy(
            allow_remote_resources=(
                ResourcePolicy().allow_remote_resources
                if args.allow_remote_resources is None
                else args.allow_remote_resources
            ),
            allowed_domains=tuple(args.allow_domain) or None,
            image_failure="error" if args.strict_images else "clickable_fallback",
        ),
        metadata=MetadataConfig(ai_export=args.ai_metadata),
        performance=PerformanceConfig(
            enabled=args.profile or args.profile_memory, track_memory=args.profile_memory
        ),
        limits=CompilationLimits(max_input_bytes=args.max_input_bytes),
        recover=args.recover,
        reproducibility=ReproducibilityConfig(enabled=not args.no_reproducible),
        validation=ValidationConfig(validate_output=not args.no_validate_output),
        cache=CacheConfig(
            ast_enabled=bool(args.ast_cache),
            directory=Path(args.ast_cache) if args.ast_cache else None,
        ),
        plugins=PluginConfig(names=tuple(args.plugin)),
        notes=NotesConfig(style=args.notes),
        citations=CitationConfig(
            bibliography=args.bibliography,
            style=args.citation_style,
            style_file=args.citation_style_file,
            bibliography_include=args.bibliography_include,
            auto_bibliography=args.auto_bibliography,
        ),
        references=ReferenceConfig(
            enabled=not args.no_crossrefs,
            captions=not args.no_crossrefs,
            equation_number_format=args.equation_numbering,
            caption_number_format=args.caption_numbering,
        ),
    )


def _parser_inspect() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mddocx inspect",
        description="Inspect DOCX structure for common rendering/package defects.",
    )
    p.add_argument("docx", type=Path)
    p.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
    p.add_argument(
        "--strict", action="store_true", help="Return exit code 2 when structural issues are found"
    )
    return p


def _main_inspect(argv: list[str]) -> int:
    p = _parser_inspect()
    args = p.parse_args(argv)
    try:
        report = inspect_docx(args.docx)
    except OSError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(report.to_json() if args.json else report.to_text())
    return 2 if args.strict and not report.ok else 0


def _parser_verify() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mddocx verify", description="Verify DOCX fidelity offline."
    )
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--bengali-font", help="Font selection used for conversion")
    parser.add_argument("--theme", choices=sorted(THEMES), default="default")
    parser.add_argument("--template", type=Path)
    parser.add_argument("--override-template-page-setup", action="store_true")
    _add_header_footer_arguments(parser)
    _add_front_matter_arguments(parser)
    parser.add_argument("--page-size", choices=("A4", "Letter"), default="A4")
    parser.add_argument("--orientation", choices=("portrait", "landscape"), default="portrait")
    parser.add_argument("--auto-landscape-tables", action="store_true")
    parser.add_argument("--notes", choices=("footnote", "endnote"), default="footnote")
    parser.add_argument("--toc", action="store_true", help="Verify a native Word table of contents")
    _add_citation_arguments(parser)
    parser.add_argument("--code-line-numbers", action="store_true")
    parser.add_argument("--code-language-labels", action="store_true")
    parser.add_argument("--no-mermaid", action="store_true")
    parser.add_argument("--no-crossrefs", action="store_true")
    parser.add_argument("--equation-numbering", choices=("document", "section"), default="document")
    parser.add_argument("--caption-numbering", choices=("document", "section"), default="document")
    return parser


def _main_verify(argv: list[str]) -> int:
    parser = _parser_verify()
    args = parser.parse_args(argv)
    header, footer = _header_footer_config(args)
    config = RenderConfig(
        theme=args.theme,
        template=args.template,
        preserve_template_page_setup=not args.override_template_page_setup,
        header=header,
        footer=footer,
        title=args.title,
        author=args.author,
        title_page=TitlePageConfig(
            enabled=args.title_page or bool(args.subtitle) or bool(args.organization),
            subtitle=args.subtitle,
            organization=args.organization,
        ),
        abstract=AbstractConfig(text=args.abstract_text, keywords=tuple(args.keyword)),
        page=PageConfig(size=args.page_size, orientation=args.orientation),
        table=TableConfig(auto_landscape=args.auto_landscape_tables),
        notes=NotesConfig(style=args.notes),
        code=CodeConfig(
            line_numbers=args.code_line_numbers, show_language_label=args.code_language_labels
        ),
        toc=TOCConfig(enabled=args.toc),
        citations=CitationConfig(
            bibliography=args.bibliography,
            style=args.citation_style,
            style_file=args.citation_style_file,
            bibliography_include=args.bibliography_include,
            auto_bibliography=args.auto_bibliography,
        ),
        mermaid=MermaidConfig(enabled=not args.no_mermaid),
        references=ReferenceConfig(
            enabled=not args.no_crossrefs,
            captions=not args.no_crossrefs,
            equation_number_format=args.equation_numbering,
            caption_number_format=args.caption_numbering,
        ),
    )
    if args.bengali_font is not None:
        config.fonts.bengali = _bangla_font_choice(args.bengali_font)
    try:
        result = Compiler(config).verify(args.source, args.output)
    except (MddocxError, OSError, ValueError) as exc:
        if args.json:
            import json

            message = (
                exc.diagnostic.to_dict() if isinstance(exc, MddocxError) else {"message": str(exc)}
            )
            print(json.dumps({"ok": False, "error": message}))
        else:
            print(exc, file=sys.stderr)
        return 2
    if args.json:
        print(result.to_json())
    else:
        print(
            f"mddocx verify: {'PASS' if result.ok else 'ISSUES'} ({result.checked_units} checked units)"
        )
        for finding in result.findings:
            location = f"{finding.source_file}:{finding.line}" if finding.line else ""
            print(f"{finding.code} {finding.part} {location} {finding.message}")
    return 0 if result.ok else 3


def _parser_accessibility() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mddocx accessibility",
        description="Audit a DOCX for common Word accessibility issues.",
    )
    p.add_argument("docx", type=Path)
    p.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
    p.add_argument("--strict", action="store_true", help="Fail on medium-or-higher findings")
    p.add_argument("--fail-on", choices=["high", "medium", "low", "info"], default=None)
    return p


def _main_accessibility(argv: list[str]) -> int:
    p = _parser_accessibility()
    args = p.parse_args(argv)
    try:
        report = audit_docx_accessibility(args.docx)
    except OSError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(report.to_json() if args.json else report.to_text())
    threshold = args.fail_on or ("medium" if args.strict else "high")
    return 0 if report.passes(threshold) else 2


def _parser_benchmark() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mddocx benchmark",
        description="Run the deterministic large-document performance gate.",
    )
    p.add_argument("--sections", type=int, default=100)
    p.add_argument("--max-seconds", type=float, default=15.0)
    p.add_argument("--max-peak-mb", type=float, default=512.0)
    p.add_argument("--json", action="store_true")
    return p


def _main_benchmark(argv: list[str]) -> int:
    p = _parser_benchmark()
    args = p.parse_args(argv)
    report = run_performance_gate(
        sections=max(1, args.sections),
        max_seconds=max(0.01, args.max_seconds),
        max_peak_memory_bytes=int(args.max_peak_mb * 1024 * 1024) if args.max_peak_mb > 0 else None,
    )
    print(report.to_json() if args.json else report.to_text())
    return 0 if report.ok else 2


def _parser_api() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mddocx api", description="Show the frozen mddocx v1 public API manifest."
    )
    p.add_argument("--json", action="store_true")
    return p


def _main_api(argv: list[str]) -> int:
    p = _parser_api()
    args = p.parse_args(argv)
    manifest = get_public_api_manifest()
    if args.json:
        print(manifest.to_json())
    else:
        print(f"mddocx public API version: {manifest.api_version}")
        print(f"Package version: {manifest.package_version}")
        print(f"Frozen public names: {len(manifest.names)}")
        for name in manifest.names:
            print(f"  {name}")
    return 0


def _parser_doctor() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mddocx doctor",
        description="Check the local mddocx runtime and optional QA capabilities.",
    )
    p.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
    return p


def _main_doctor(argv: list[str]) -> int:
    p = _parser_doctor()
    args = p.parse_args(argv)
    report = run_doctor()
    print(report.to_json() if args.json else report.to_text())
    return 0 if report.ok else 2


def _main_visual_qa(argv: list[str]) -> int:
    import tempfile

    p = argparse.ArgumentParser(
        prog="mddocx visual-qa",
        description=(
            "Render a DOCX to pages and compare it with a visual baseline. Optional: this is a "
            "secondary layout cross-check for maintainers, and it needs LibreOffice/soffice plus "
            "pdftoppm or Microsoft Word on Windows. Converting a document and validating its "
            "structure need none of them."
        ),
    )
    p.add_argument("docx", type=Path)
    p.add_argument("--baseline-dir", type=Path, required=True)
    p.add_argument("--threshold", type=float, default=0.985)
    p.add_argument("--dpi", type=int, default=144)
    p.add_argument(
        "--update-baseline",
        action="store_true",
        help="Replace the baseline with the current rendered pages",
    )
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    try:
        with tempfile.TemporaryDirectory(prefix="mddocx-visual-pages-") as tmp:
            render_docx_pages(args.docx, tmp, dpi=args.dpi)
            if args.update_baseline:
                pages = update_visual_baseline(tmp, args.baseline_dir)
                print(f"Updated visual baseline with {len(pages)} page(s): {args.baseline_dir}")
                return 0
            report = compare_visual_pages(args.baseline_dir, tmp, threshold=args.threshold)
            print(report.to_json() if args.json else report.to_text())
            return 0 if report.ok else 2
    except (OSError, VisualQAUnavailable) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


def _main_template(argv: list[str]) -> int:
    if not argv or argv[0] != "inspect":
        print("Usage: mddocx template inspect TEMPLATE.docx [--json]", file=sys.stderr)
        return 2
    p = argparse.ArgumentParser(
        prog="mddocx template inspect",
        description="Inspect a Word template's page setup, styles, and headers/footers.",
    )
    p.add_argument("template", type=Path)
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv[1:])
    try:
        report = inspect_template(args.template)
    except (MddocxError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(report.to_json() if args.json else report.to_text())
    return 0


def _resolve_project_output(manifest, raw: Path | None) -> Path | None:
    if raw is None:
        return None
    return raw.resolve() if raw.is_absolute() else (manifest.root / raw).resolve()


def _parser_build() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mddocx build", description="Build a multi-file mddocx project from mddocx.yml."
    )
    p.add_argument(
        "project", nargs="?", default=".", type=Path, help="Project directory or mddocx.yml"
    )
    p.add_argument("-o", "--output", type=Path, help="Override the project output path")
    p.add_argument(
        "--force", action="store_true", help="Rebuild even when all dependencies are unchanged"
    )
    p.add_argument(
        "--check", action="store_true", help="Parse the complete project without writing DOCX"
    )
    p.add_argument("--json", action="store_true", help="Emit machine-readable build information")
    p.add_argument("--open", action="store_true", help="Open the generated project DOCX")
    p.add_argument(
        "--recover", action="store_true", help="Write annotated output for recoverable blocks"
    )
    return p


def _main_build(argv: list[str]) -> int:
    p = _parser_build()
    args = p.parse_args(argv)
    target = None
    published = False
    try:
        manifest = load_project(args.project)
        target = _resolve_project_output(manifest, args.output) or manifest.output
        if args.check:
            compiled = compile_project(manifest, recover=args.recover)
            payload = {
                "manifest": str(manifest.path),
                "sources": compiled.source_count,
                "includes": compiled.include_count,
                "dependencies": [str(x) for x in compiled.dependencies],
                "diagnostics": [item.to_dict() for item in compiled.diagnostics],
            }
            if args.json:
                import json

                print(json.dumps(payload, indent=2, ensure_ascii=False))
            else:
                print(f"OK {manifest.path}")
                print(f"Sources: {compiled.source_count}")
                print(f"Includes: {compiled.include_count}")
                print(f"Dependencies: {len(compiled.dependencies)}")
                _report_diagnostics(compiled.diagnostics)
            return 0
        result = build_project(
            manifest,
            recover=args.recover,
            output=target,
            force=args.force,
        )
        published = result.built
        if args.json:
            print(result.to_json())
        else:
            status = "BUILT" if result.built else "UP-TO-DATE"
            print(f"{status} {result.output_path}")
            print(f"Dependencies: {len(result.dependencies)}")
            print(f"Fingerprint: {result.fingerprint}")
            _report_diagnostics(result.diagnostics)
        add_recent(
            source=result.project_file,
            output=result.output_path,
            action="build",
            workspace=manifest.root,
            settings={"fingerprint": result.fingerprint},
        )
        if args.open:
            open_path(result.output_path)
        return 3 if result.recovered else 0
    except (MddocxError, OSError, ValueError) as exc:
        print(exc if isinstance(exc, MddocxError) else f"ERROR: {exc}", file=sys.stderr)
        if not args.check and not published:
            _report_previous_output(target)
        return 2


def _parser_watch() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mddocx watch", description="Watch Markdown or a project and rebuild on changes."
    )
    p.add_argument(
        "project",
        nargs="?",
        default=".",
        type=Path,
        help="Markdown file, project directory, or mddocx.yml",
    )
    p.add_argument("-o", "--output", type=Path, help="Override the project output path")
    p.add_argument("--interval", type=float, help="Polling interval in seconds")
    p.add_argument(
        "--once", action="store_true", help="Build once using the watch pipeline, then exit"
    )
    p.add_argument("--quiet", action="store_true")
    return p


def _main_watch(argv: list[str]) -> int:
    p = _parser_watch()
    args = p.parse_args(argv)
    try:
        if (
            args.project.suffix.lower() in {".md", ".markdown", ".mdown", ".mkd"}
            and not args.project.is_dir()
        ):
            from .watch import watch_file

            source = args.project.resolve()
            target = args.output or source.with_suffix(".docx")
            interval = args.interval if args.interval is not None else 0.25
            if not 0 < interval < float("inf"):
                raise ValueError("watch interval must be positive and finite")

            def show_file(result) -> None:
                if not args.quiet:
                    print(f"BUILT {result.output_path}", flush=True)
                    _report_diagnostics(result.diagnostics)

            def show_error(exc: Exception) -> None:
                print(exc, file=sys.stderr, flush=True)
                _report_previous_output(target)

            watch_file(
                source,
                target,
                interval=interval,
                once=args.once,
                on_build=show_file,
                on_error=show_error,
            )
            return 0
        manifest = load_project(args.project)
        output = _resolve_project_output(manifest, args.output)

        def show(event: ProjectWatchEvent) -> None:
            if args.quiet:
                return
            if event.kind == "change":
                names = ", ".join(
                    str(p.relative_to(manifest.root)) if p.is_relative_to(manifest.root) else str(p)
                    for p in event.changed[:8]
                )
                extra = " ..." if len(event.changed) > 8 else ""
                print(f"CHANGE {names}{extra}")
            elif event.kind == "build" and event.result is not None:
                status = "BUILT" if event.result.built else "UP-TO-DATE"
                print(f"{status} {event.result.output_path}")
            elif event.kind == "error":
                print(f"ERROR: {event.error}", file=sys.stderr)

        watch_project(
            manifest.path,
            interval=args.interval,
            output=output,
            once=args.once,
            on_event=show,
        )
        return 0
    except KeyboardInterrupt:
        if not args.quiet:
            print("Stopped.")
        return 0
    except (MddocxError, OSError, ValueError) as exc:
        print(exc if isinstance(exc, MddocxError) else f"ERROR: {exc}", file=sys.stderr)
        return 2


def _main_project(argv: list[str]) -> int:
    if not argv:
        print("Usage: mddocx project {init|info} ...", file=sys.stderr)
        return 2
    command = argv[0]
    if command == "init":
        p = argparse.ArgumentParser(
            prog="mddocx project init", description="Create a starter mddocx.yml project."
        )
        p.add_argument("directory", nargs="?", default=".", type=Path)
        p.add_argument("--force", action="store_true", help="Replace an existing mddocx.yml")
        args = p.parse_args(argv[1:])
        try:
            path = init_project(args.directory, force=args.force)
            print(path)
            return 0
        except (OSError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
    if command == "info":
        p = argparse.ArgumentParser(
            prog="mddocx project info",
            description="Show project sources and resolved dependencies.",
        )
        p.add_argument("project", nargs="?", default=".", type=Path)
        p.add_argument("--json", action="store_true")
        args = p.parse_args(argv[1:])
        try:
            info = project_info(args.project)
            if args.json:
                import json

                print(json.dumps(info, indent=2, ensure_ascii=False))
            else:
                print(f"Manifest: {info['manifest']}")
                print(f"Output: {info['output']}")
                print(f"Sources: {info['source_count']}")
                print(f"Includes: {info['include_count']}")
                print("Dependencies:")
                for dep in info["dependencies"]:
                    print(f"  {dep}")
            return 0
        except (MddocxError, OSError, ValueError) as exc:
            print(exc if isinstance(exc, MddocxError) else f"ERROR: {exc}", file=sys.stderr)
            return 2
    print(f"Unknown project command: {command}", file=sys.stderr)
    return 2


def _main_data(argv: list[str]) -> int:
    if not argv or argv[0] != "inspect":
        print("Usage: mddocx data inspect DATA.{csv,json} [--json]", file=sys.stderr)
        return 2
    p = argparse.ArgumentParser(
        prog="mddocx data inspect",
        description="Inspect a CSV/JSON data source before using it in a chart or imported table.",
    )
    p.add_argument("data", type=Path)
    p.add_argument("--json", action="store_true")
    p.add_argument("--max-rows", type=int, default=10_000)
    p.add_argument("--max-columns", type=int, default=100)
    args = p.parse_args(argv[1:])
    try:
        data = load_tabular_data(args.data, max_rows=args.max_rows, max_columns=args.max_columns)
    except (MddocxError, OSError, ValueError) as exc:
        print(exc if isinstance(exc, MddocxError) else f"ERROR: {exc}", file=sys.stderr)
        return 2
    payload = {"path": str(args.data), "columns": data.columns, "rows": len(data.rows)}
    if args.json:
        import json

        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(f"Data source: {args.data}")
        print(f"Rows: {len(data.rows)}")
        print(f"Columns ({len(data.columns)}): {', '.join(data.columns)}")
    return 0


def _main_metadata(argv: list[str]) -> int:
    if not argv or argv[0] not in {"inspect", "clean"}:
        print(
            "Usage: mddocx metadata inspect FILE [--policy auto|strip|keep] [--json]\n       mddocx metadata clean FILE -o CLEAN.md [--policy auto|strip|keep]",
            file=sys.stderr,
        )
        return 2
    command = argv[0]
    p = argparse.ArgumentParser(
        prog=f"mddocx metadata {command}",
        description="Inspect or remove AI/chat export metadata from Markdown without executing or rendering it.",
    )
    p.add_argument("markdown", type=Path)
    p.add_argument("--policy", choices=["auto", "strip", "keep"], default="auto")
    p.add_argument("--json", action="store_true")
    if command == "clean":
        p.add_argument("-o", "--output", required=True, type=Path)
    args = p.parse_args(argv[1:])
    try:
        raw = acquire_markdown_source(args.markdown, CompilationLimits().max_input_bytes).text
        result = sanitize_markdown_metadata(raw, MetadataConfig(ai_export=args.policy))
        if command == "clean":
            atomic_write_bytes(args.output, result.markdown.encode("utf-8"))
    except (MddocxError, OSError, ValueError) as exc:
        if args.json:
            error = (
                exc.diagnostic.to_dict() if isinstance(exc, MddocxError) else {"message": str(exc)}
            )
            print(jsonlib.dumps({"ok": False, "error": error}))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if command == "clean":
        if args.json:
            payload = result.report.to_dict() | {"output": str(args.output)}
            import json as _json

            print(_json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(args.output)
        return 0
    if args.json:
        print(result.report.to_json())
    else:
        r = result.report
        print(f"Policy: {r.policy}")
        print(f"AI/export metadata detected: {'yes' if r.detected_export_metadata else 'no'}")
        print(f"Removed source lines: {r.removed_lines}")
        print(f"Removed blocks: {r.removed_blocks}")
        print(
            f"Removed front-matter fields: {', '.join(r.removed_front_matter_keys) if r.removed_front_matter_keys else '(none)'}"
        )
        if r.reasons:
            print("Reasons:")
            for reason in r.reasons:
                print(f"  - {reason}")
    return 0


def _parser_math_check() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mddocx math-check",
        description="Inspect equations before DOCX conversion.",
    )
    parser.add_argument("input", type=Path)
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Return exit code 3 when any equation needs a fallback",
    )
    return parser


def _main_math_check(argv: list[str]) -> int:
    parser = _parser_math_check()
    args = parser.parse_args(argv)
    try:
        report = inspect_math_file(args.input)
    except (OSError, ValueError, MddocxError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(report.to_json() if args.json else report.to_text())
    return 3 if args.strict and not report.ok else 0


def _parser_link_check() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mddocx link-check",
        description="Check ordinary Markdown and bibliography links without changing the document.",
    )
    parser.add_argument("input", type=Path)
    parser.add_argument("--bibliography", type=Path)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="Fail for confirmed broken links")
    parser.add_argument(
        "--offline", action="store_true", help="Collect links without network access"
    )
    parser.add_argument("--timeout", type=float, default=8.0)
    return parser


def _main_link_check(argv: list[str]) -> int:
    parser = _parser_link_check()
    args = parser.parse_args(argv)
    try:
        markdown = args.input.read_text(encoding="utf-8-sig")
        bibliography = BibliographyDatabase.load(args.bibliography)
        results = LinkChecker(timeout=args.timeout, offline=args.offline).check_all(
            collect_links(markdown, bibliography)
        )
    except (OSError, ValueError, MddocxError) as exc:
        if args.json:
            error = (
                exc.diagnostic.to_dict() if isinstance(exc, MddocxError) else {"message": str(exc)}
            )
            print(jsonlib.dumps({"ok": False, "error": error}))
        else:
            print(exc if isinstance(exc, MddocxError) else f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(results_json(results) if args.json else results_text(results))
    return 3 if args.strict and any(item.broken for item in results) else 0


def _parser_shell() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mddocx shell", description="Open the interactive mddocx console."
    )
    p.add_argument("workspace", nargs="?", default=".", type=Path)
    p.add_argument("--no-menu", action="store_true", help="Start directly at the REPL prompt")
    return p


def _main_shell(argv: list[str]) -> int:
    p = _parser_shell()
    args = p.parse_args(argv)
    try:
        return run_shell(args.workspace, show_menu=not args.no_menu)
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


def _parser_recent() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mddocx recent",
        description="Show recently generated DOCX files. Paths/settings only are stored; document content is never stored.",
    )
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--json", action="store_true")
    return p


def _main_recent(argv: list[str]) -> int:
    p = _parser_recent()
    args = p.parse_args(argv)
    items = load_recent(limit=max(0, args.limit))
    if args.json:
        import json
        from dataclasses import asdict

        print(json.dumps([asdict(item) for item in items], indent=2, ensure_ascii=False))
    else:
        if not items:
            print("No recent mddocx outputs recorded.")
        for index, item in enumerate(items, start=1):
            print(f"{index}. {item.source} -> {item.output} [{item.action}] {item.created_at}")
    return 0


def _parser_open() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mddocx open",
        description="Open a DOCX using the operating-system default application.",
    )
    p.add_argument("docx", nargs="?", type=Path)
    return p


def _main_open(argv: list[str]) -> int:
    p = _parser_open()
    args = p.parse_args(argv)
    target = args.docx
    if target is None:
        recent = load_recent(limit=1)
        if not recent:
            print("ERROR: no recent DOCX is available", file=sys.stderr)
            return 2
        target = Path(recent[0].output)
    try:
        open_path(target)
        print(target)
        return 0
    except OSError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


def _report_diagnostics(diagnostics: tuple[Diagnostic, ...]) -> None:
    """Surface warnings and errors on stderr, leaving generated paths on stdout."""
    for item in diagnostics:
        if item.severity in ("warning", "error"):
            print(str(item), file=sys.stderr)


def _bangla_font_choice(value: str | None) -> str | None:
    """Map ``--bengali-font`` onto the configured Bangla font slot."""
    if value is None or not value.strip():
        return DEFAULT_BENGALI_FONT
    choice = value.strip()
    if choice.casefold() in {"none", "off", "disable", "disabled"}:
        return None
    return choice


def warn_about_import_conflict() -> bool:
    """Report another distribution that also provides the ``mddocx`` package.

    mddocx is published as ``mddocx-native``, but an unrelated PyPI project named
    ``mddocx`` ships the same ``mddocx`` import package and the same ``mddocx``
    console script, so the two overwrite each other inside ``site-packages``.
    Explaining that in one actionable message is far better than the confusing
    failures it otherwise produces.
    """
    conflicts = conflicting_distributions()
    if not conflicts:
        return False
    print(
        "WARNING: conflicting mddocx installation detected.\n"
        f"{install_conflict_message(conflicts)}",
        file=sys.stderr,
    )
    return True


def _main_first_run() -> int:
    """Onboard an interactive invocation that supplied no arguments."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        # Non-interactive callers keep the scriptable argparse usage error.
        build_parser().parse_args([])
        return 2
    print(
        f"mddocx {__version__} - Markdown to editable Word documents\n"
        "\n"
        "No input was given, so the guided console is starting.\n"
        "  Convert a file:      mddocx report.md -o report.docx\n"
        "  Check this machine:  mddocx doctor\n"
        "  Full command list:   mddocx --help\n"
    )
    return _main_shell([])


def _parser_completions() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mddocx completions")
    parser.add_argument("shell", choices=("bash", "zsh", "fish", "powershell"))
    return parser


def _main_completions(argv: list[str]) -> int:
    from .completions import completion_script

    args = _parser_completions().parse_args(argv)
    print(
        completion_script(
            args.shell,
            build_parser(),
            {name: factory() if factory else None for name, (_, factory) in _COMMANDS.items()},
        )
    )
    return 0


def _parser_capabilities() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mddocx capabilities")
    parser.add_argument("--json", action="store_true")
    return parser


def _main_capabilities(argv: list[str]) -> int:
    import json
    from importlib.resources import files

    args = _parser_capabilities().parse_args(argv)
    data = files("mddocx")
    matrix = json.loads(data.joinpath("feature-matrix.json").read_text(encoding="utf-8"))
    if args.json:
        from dataclasses import fields, is_dataclass

        def config_keys(config, prefix=""):
            for item in fields(config):
                name = prefix + item.name
                value = getattr(config, item.name)
                if is_dataclass(value):
                    yield from config_keys(value, name + ".")
                else:
                    yield name

        matrix["diagnostics"] = json.loads(
            data.joinpath("diagnostic-catalog.json").read_text(encoding="utf-8")
        )
        matrix["commands"] = sorted(_COMMANDS)
        matrix["python_config_keys"] = sorted(config_keys(RenderConfig()))
        print(json.dumps(matrix, ensure_ascii=True, indent=2))
    else:
        for feature in matrix["features"]:
            print(f"{feature['id']}: {feature['syntax']}")
    return 0


_COMMANDS = {
    "shell": (_main_shell, _parser_shell),
    "recent": (_main_recent, _parser_recent),
    "open": (_main_open, _parser_open),
    "build": (_main_build, _parser_build),
    "watch": (_main_watch, _parser_watch),
    "project": (_main_project, None),
    "inspect": (_main_inspect, _parser_inspect),
    "verify": (_main_verify, _parser_verify),
    "doctor": (_main_doctor, _parser_doctor),
    "accessibility": (_main_accessibility, _parser_accessibility),
    "benchmark": (_main_benchmark, _parser_benchmark),
    "api": (_main_api, _parser_api),
    "visual-qa": (_main_visual_qa, None),
    "template": (_main_template, None),
    "data": (_main_data, None),
    "metadata": (_main_metadata, None),
    "math-check": (_main_math_check, _parser_math_check),
    "link-check": (_main_link_check, _parser_link_check),
    "completions": (_main_completions, _parser_completions),
    "capabilities": (_main_capabilities, _parser_capabilities),
}


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    warn_about_import_conflict()
    if not raw:
        return _main_first_run()
    command = _COMMANDS.get(raw[0])
    if command is not None:
        return command[0](raw[1:])
    args = build_parser().parse_args(raw)
    config = _config_from_args(args)
    output = None
    published = False
    source = None
    compiler = None
    failure_reports = False
    records = []

    def finish(code: int, error: Diagnostic | None = None) -> int:
        if args.json:
            print(
                jsonlib.dumps(
                    {
                        "status": {0: "ok", 2: "failed", 3: "recovered"}[code],
                        "exit_code": code,
                        "results": records,
                        "diagnostics": [error.to_dict()] if error else [],
                    },
                    ensure_ascii=True,
                )
            )
        elif error is not None:
            print(error, file=sys.stderr)
        return code

    def record(path, target, status, diagnostics):
        if args.json:
            records.append(
                {
                    "input": str(path),
                    "output": str(target) if target else None,
                    "status": status,
                    "diagnostics": [item.to_dict() for item in diagnostics],
                }
            )

    def fail(diagnostic: Diagnostic) -> int:
        if source is None or published:
            return finish(2, diagnostic)
        diagnostics = compiler._diagnostics if compiler is not None else ()
        if diagnostic not in diagnostics:
            diagnostics += (diagnostic,)
        diagnostics = tuple(
            item if item.source_file else replace(item, source_file=str(source))
            for item in diagnostics
        )
        record(source, None, "failed", diagnostics)
        if not args.json:
            _report_diagnostics(diagnostics)
            _report_previous_output(output)
        if failure_reports:
            reporter = DiagnosticReporter(list(diagnostics))
            try:
                dependencies = compiler._dependencies if compiler is not None else ()
                for index, path in enumerate(diagnostic_paths):
                    others = diagnostic_paths[:index] + diagnostic_paths[index + 1 :]
                    validate_output_path(path, (*protected, *dependencies, *others))
                _write_text_target(args.diagnostics_json, reporter.to_json())
                _write_text_target(args.diagnostics_sarif, reporter.to_sarif())
            except MddocxError as report_error:
                return finish(
                    2, report_error.diagnostic if report_error.diagnostic != diagnostic else None
                )
            except (OSError, ValueError) as report_error:
                return finish(2, Diagnostic("error", "CLI404", str(report_error)))
            except Exception as report_error:
                if not args.json and args.traceback:
                    traceback.print_exc()
                return finish(
                    2,
                    Diagnostic(
                        "error",
                        "INTERNAL500",
                        f"Unexpected {type(report_error).__name__}: {report_error}",
                    ),
                )
        return finish(2)

    try:
        if args.json and (args.open or "-" in (args.diagnostics_json, args.diagnostics_sarif)):
            return finish(
                2,
                Diagnostic(
                    "error",
                    "CLI401",
                    "--json requires an unattended run with diagnostic reports directed to files.",
                ),
            )
        sources = collect_markdown_inputs(args.input, recursive=args.recursive)
        if not sources:
            return finish(2, Diagnostic("error", "CLI402", "No Markdown inputs found."))

        batch_mode = (
            len(sources) > 1 or any(p.is_dir() for p in args.input) or args.output_dir is not None
        )
        diagnostic_paths = tuple(
            Path(path)
            for path in (args.diagnostics_json, args.diagnostics_sarif)
            if path and path != "-"
        )
        if args.check:
            status = 0
            reporter = DiagnosticReporter()
            protected = set(sources)
            for source in sources:
                protected.update(
                    configuration_dependencies(config, Path(config.base_dir or source.parent))
                )
                service = None
                diagnostics = ()
                failed = False
                try:
                    service = MarkdownWord(config)
                    service.check_file(source)
                    diagnostics = service.diagnostics
                except MddocxError as exc:
                    diagnostics = service.diagnostics if service is not None else ()
                    if exc.diagnostic not in diagnostics:
                        diagnostics += (exc.diagnostic,)
                    failed = True
                except (OSError, ValueError) as exc:
                    diagnostics = (Diagnostic("error", "CLI404", str(exc), str(source)),)
                    failed = True
                finally:
                    if service is not None:
                        protected.update(service._dependencies)
                    service = None
                # After fail-fast, inspect remaining inputs only to protect report destinations.
                if args.fail_fast and status:
                    continue
                diagnostics = tuple(
                    item if item.source_file else replace(item, source_file=str(source))
                    for item in diagnostics
                )
                reporter.diagnostics.extend(diagnostics)
                record(source, None, "failed" if failed else "ok", diagnostics)
                if failed:
                    if not args.json:
                        _report_diagnostics(diagnostics)
                    status = 2
                    if args.fail_fast and not diagnostic_paths:
                        break
                elif not args.json:
                    print(source)
                    _report_diagnostics(diagnostics)
            source = None
            for index, path in enumerate(diagnostic_paths):
                others = diagnostic_paths[:index] + diagnostic_paths[index + 1 :]
                validate_output_path(path, (*protected, *others))
            _write_text_target(args.diagnostics_json, reporter.to_json())
            _write_text_target(args.diagnostics_sarif, reporter.to_sarif())
            return finish(status)

        if batch_mode:
            if args.output is not None:
                return finish(
                    2,
                    Diagnostic(
                        "error",
                        "CLI403",
                        "--output cannot be combined with batch conversion; use --output-dir.",
                    ),
                )
            output_dir = args.output_dir or Path(".")
            results = render_many(
                sources,
                output_dir,
                config,
                fail_fast=args.fail_fast,
                jobs=args.jobs,
                report_paths=diagnostic_paths,
            )
            status = 0
            reporter = DiagnosticReporter()
            for batch_result in results:
                diagnostics = batch_result.diagnostics
                if not batch_result.ok and not any(
                    item.severity == "error" for item in diagnostics
                ):
                    diagnostics += (
                        Diagnostic("error", "CLI404", batch_result.error or "Conversion failed."),
                    )
                diagnostics = tuple(
                    item
                    if item.source_file
                    else replace(item, source_file=str(batch_result.input_path))
                    for item in diagnostics
                )
                reporter.diagnostics.extend(diagnostics)
                if batch_result.ok:
                    published = True
                    record(
                        batch_result.input_path,
                        batch_result.output_path,
                        "recovered" if batch_result.recovered else "ok",
                        diagnostics,
                    )
                    if not args.json:
                        print(batch_result.output_path)
                        _report_diagnostics(diagnostics)
                    if batch_result.recovered and status == 0:
                        status = 3
                else:
                    record(batch_result.input_path, None, "failed", diagnostics)
                    if not args.json:
                        _report_diagnostics(
                            tuple(item for item in diagnostics if item.severity == "warning")
                        )
                        print(
                            f"ERROR {batch_result.input_path}: {batch_result.error}",
                            file=sys.stderr,
                        )
                    status = 2
            source = None
            _write_text_target(args.diagnostics_json, reporter.to_json())
            _write_text_target(args.diagnostics_sarif, reporter.to_sarif())
            return finish(status)

        source = sources[0]
        output = args.output or source.with_suffix(".docx")
        protected = [
            source,
            output,
            *configuration_dependencies(config, Path(config.base_dir or source.parent)),
        ]
        for index, path in enumerate(diagnostic_paths):
            other_paths = diagnostic_paths[:index] + diagnostic_paths[index + 1 :]
            validate_output_path(path, [*protected, *other_paths])
        failure_reports = bool(args.diagnostics_json or args.diagnostics_sarif)
        compiler = Compiler(config)
        if diagnostic_paths:
            result = compiler.compile_file(source, output, report_paths=tuple(diagnostic_paths))
        else:
            result = compiler.compile_file(source, output)
        published = True
        record(source, output, "recovered" if result.recovered else "ok", result.diagnostics)
        if not args.json:
            print(output)
            _report_diagnostics(result.diagnostics)
            add_recent(
                source=source,
                output=output,
                action="render",
                workspace=Path.cwd(),
                settings={"theme": args.theme},
            )
        if args.open:
            open_path(output)
        _write_text_target(args.diagnostics_json, result.diagnostics_json())
        _write_text_target(args.diagnostics_sarif, result.diagnostics_sarif())
        if args.profile or args.profile_memory:
            if args.json:
                records[-1]["stats"] = jsonlib.loads(result.stats.to_json())
            else:
                print(result.stats.to_json())
        return finish(3 if result.recovered else 0)
    except MddocxError as exc:
        return fail(exc.diagnostic)
    except (OSError, ValueError) as exc:
        return fail(Diagnostic("error", "CLI404", str(exc), str(source) if source else None))
    except Exception as exc:  # noqa: BLE001 - a user must never see a raw traceback
        # Anything reaching here is an mddocx defect rather than a bad document,
        # so say so instead of dumping an internal stack trace.
        if not args.json:
            print(
                "  This is an mddocx defect. Re-run with --traceback for the full stack, "
                "and report it at https://github.com/TasinAhmed2508/mddocx/issues",
                file=sys.stderr,
            )
            if getattr(args, "traceback", False):
                traceback.print_exc()
        return fail(Diagnostic("error", "INTERNAL500", f"Unexpected {type(exc).__name__}: {exc}"))


def _report_previous_output(path: Path | None) -> None:
    if path is not None and path.is_file():
        print(f"Previous output left in place: {path}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
