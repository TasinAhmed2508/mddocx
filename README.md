# mddocx

[![PyPI](https://img.shields.io/pypi/v/mddocx-native)](https://pypi.org/project/mddocx-native/)
[![Python](https://img.shields.io/pypi/pyversions/mddocx-native)](https://pypi.org/project/mddocx-native/)
[![CI](https://github.com/TasinAhmed2508/mddocx/actions/workflows/ci.yml/badge.svg)](https://github.com/TasinAhmed2508/mddocx/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/TasinAhmed2508/mddocx)](https://github.com/TasinAhmed2508/mddocx/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Deterministic Markdown-to-DOCX compilation for professional, editable Microsoft Word documents.

mddocx converts Markdown into native Word structures instead of screenshots or flattened pages. Headings, lists, tables, equations, charts, links, references, footnotes, headers, footers, and other document elements remain editable in Microsoft Word.

## Watch the demonstration

See Markdown become an editable Word report in this 75-second walkthrough: complex
equations, merged tables with repeating headers, portrait/landscape sections, images,
and Bangla/English output.

https://github.com/user-attachments/assets/89e50881-a27c-4c75-ae0b-34969ebf36de

[Watch or download the full-resolution 1080p video](https://github.com/TasinAhmed2508/mddocx/releases/download/1.5.1/mddocx-explainer.mp4).

<details>
<summary>Preview: editable Word equations</summary>

[![Native Word equations shown in the demonstration](docs/assets/mddocx-demo.png)](https://github.com/TasinAhmed2508/mddocx/releases/download/1.5.1/mddocx-explainer.mp4)

</details>

**Runtime dependencies install with the package.** Core conversion writes OOXML directly
and needs no office suite, Java, or browser. Local reports convert without network access;
remote image downloads follow the configured resource policy. Output validation checks
package structure, relationships, XML safety, and supported OOXML element ordering before
publication. Offline source-to-DOCX verification checks the content covered by the feature
matrix. Word or LibreOffice can provide separate evidence for visual layout and pagination.

## What it does

- Converts Markdown files or strings into native DOCX documents.
- Runs anywhere Python 3.11+ runs: no office suite, no Word, no Java, no browser, and no
  network access needed to convert, and no external tool needed to check the result.
- Validates its own output in-process: OOXML content model, relationships, XML safety, and
  structural fidelity, reported as diagnostics.
- Preserves editable Word headings, paragraphs, lists, tables, hyperlinks, and code blocks.
- Supports nested lists, task lists, blockquotes, callouts, page breaks, and section breaks.
- Produces editable Word equations using OMML rather than images.
- Creates editable Office charts backed by embedded Excel workbooks.
- Supports CSV and JSON data for charts and native Word tables.
- Handles local, HTTPS, and Base64 `data:image/...;base64,...` images, plus captions, bookmarks,
  cross-references, footnotes, endnotes, and citations.
- Supports themes, fonts, templates, right-to-left text, headers, footers, tables of contents, and page fields.
- Provides project mode for compiling multiple Markdown chapters into one document.
- Includes diagnostics, document inspection, accessibility checks, and profiling utilities.
- Provides privacy-aware metadata handling for exported AI/chat conversations.
- Accepts common equation syntax copied from ChatGPT, Claude, Gemini, and other MathJax/LaTeX-producing assistants.
- Keeps multilingual documents correct with per-script font slots, right-to-left direction, and CJK East Asian fonts.

## Installation

mddocx requires Python 3.11 or newer.

### Install 1.5.2 from GitHub

The Report theme, offline fidelity verification, recovery, and other 1.5 improvements
described here are included in the
[1.5.2 GitHub release](https://github.com/TasinAhmed2508/mddocx/releases/tag/1.5.2):

```bash
python -m pip install --upgrade "https://github.com/TasinAhmed2508/mddocx/releases/download/1.5.2/mddocx_native-1.5.2-py3-none-any.whl"
```

### Install from PyPI

The distribution is published as `mddocx-native`; the Python import and command remain `mddocx`.
The command above selects 1.5.2 exactly; this command installs the version published on PyPI:

```bash
python -m pip install --upgrade mddocx-native
```

> **Install `mddocx-native`, not `mddocx`.** An unrelated PyPI project owns the name `mddocx`
> and ships the same `mddocx` package directory and the same `mddocx` command. Installing both
> makes them overwrite each other, so always use the `mddocx-native` distribution name.
> mddocx reports the conflict when it starts, and `mddocx doctor` lists it too.

Verify the installation:

```bash
mddocx --version
mddocx-native --version   # same program; refuses to run when another project overwrote it
mddocx doctor
```

`mddocx doctor` reports the Python version, the dependencies it found, the JavaScript runtime
and math engine it will actually use, and whether another distribution is competing for the
`mddocx` package. It exits with status 2 when something needs attention.

### Install a downloaded wheel

Download the `.whl` file from the [latest GitHub Release](https://github.com/TasinAhmed2508/mddocx/releases/latest), open a terminal in the download directory, and run:

```bash
python -m pip install ./mddocx_native-1.5.2-py3-none-any.whl
```

On Windows PowerShell, the equivalent command is:

```powershell
python -m pip install .\mddocx_native-1.5.2-py3-none-any.whl
```

You can also install the wheel directly from the 1.5.2 GitHub release:

```bash
python -m pip install "https://github.com/TasinAhmed2508/mddocx/releases/download/1.5.2/mddocx_native-1.5.2-py3-none-any.whl"
```

### Install from GitHub

```bash
python -m pip install "git+https://github.com/TasinAhmed2508/mddocx.git@1.5.2"
```

### Install for local development

```bash
git clone https://github.com/TasinAhmed2508/mddocx.git
cd mddocx
python -m pip install -e ".[dev]"
```

The standard install includes SVG rasterization, local CSL citation styles, and the bundled
MathJax sidecar with a Node runtime on supported platforms. The Node wheel download is roughly
42–63 MB depending on platform. Binary builds cover Windows x64/ARM64, macOS 13 or newer
on Intel/Apple Silicon, and Linux x64/ARM64 with glibc 2.28+ or musl 1.2+.
The pure-Python equation engine remains available as a fallback.

For tools and unattended scripts:

    python -m pip install --upgrade "https://github.com/TasinAhmed2508/mddocx/releases/download/1.5.2/mddocx_native-1.5.2-py3-none-any.whl"
    python -m mddocx report.md -o report.docx --json
    python -m mddocx verify report.md report.docx --json

Conversion JSON is a single object with the overall exit code, diagnostics, and an ordered list
of per-file results. Each result records the source, the published output if any, its status,
and its diagnostics. Conversion reports recovered output with exit 3 and failures with exit 2.

### Install troubleshooting

- **`mddocx --version` prints something like `0.5.x`.** The unrelated PyPI project `mddocx` is
  installed as well; the two share one package directory and one command, so whichever was
  installed last wins. Remove both and reinstall this distribution:

  ```bash
  python -m pip uninstall -y mddocx mddocx-native
  python -m pip install --force-reinstall "https://github.com/TasinAhmed2508/mddocx/releases/download/1.5.2/mddocx_native-1.5.2-py3-none-any.whl"
  ```

  Afterwards use `mddocx-native` (or `python -m mddocx`) so the shared command name cannot be
  taken over again.
- **`mddocx: command not found`.** The Python script directory is not on `PATH`. Every command
  is also available as `python -m mddocx ...`, which needs no `PATH` change.
- **`No matching distribution found for mddocx-native`.** mddocx requires Python 3.11 or newer;
  check `python --version`.
- **`Could not find a version that satisfies the requirement bijoy2unicode`.** That dependency
  is published as a source distribution only, so `--only-binary=:all:` and wheel-only mirrors
  cannot install it. Allow source builds for that package.
- **`mddocx doctor` reports no JavaScript runtime.** Equations still render through the
  pure-Python engine. On supported systems, reinstall mddocx-native to restore the packaged
  runtime, or set MDDOCX_NODE to an existing local runtime.
- **An SVG failed to convert.** Run mddocx doctor to exercise the installed SVG backend.
  SVG support ships with the standard install.
- **Bangla text looks wrong in Word.** The default automatically chooses SutonnyMJ when it is
  installed, or an installed Unicode Bangla font otherwise. Install the selected font on the
  machine opening the DOCX, or use `--bengali-font none` to keep Bangla text as Unicode.
- **`mddocx` starts the interactive console.** Running it with no arguments on a terminal opens
  the guided console. `mddocx --help` lists every command, and `mddocx FILE.md` converts
  directly.

## Quick start

Create a file named report.md:

    # Quarterly Report

    ## Summary

    This report is generated from Markdown and remains fully editable in Word.

    | Metric | Value |
    | --- | ---: |
    | Revenue | 125,000 |
    | Growth | 18% |

Convert it to Word:

    mddocx report.md -o report.docx

The output must be different from the input and template files. Project builds also protect
their source and resource files. Documents are replaced only after a complete file has been
written, so a failed write leaves any previous output intact.

## Command-line interface

    mddocx document.md -o document.docx
    mddocx document.md --theme academic
    mddocx document.md --template company.docx
    mddocx document.md --toc --page-numbers
    mddocx document.md --header "Project Report" --footer "Confidential"
    mddocx document.md --diagnostics-json diagnostics.json
    mddocx document.md --strict-math
    mddocx math-check document.md
    mddocx inspect document.docx --strict
    mddocx accessibility document.docx --strict
    mddocx doctor
    mddocx api --json

For multi-file document projects:

    mddocx project init report
    mddocx build report
    mddocx project info report
    mddocx watch report

Project builds check that consumed local inputs remain unchanged before publishing.
If an editor changes an input during conversion, `PROJECT830` identifies the file;
the previous DOCX stays in place. Retry the build, or let project watch retry it
automatically. A `CACHE403` warning after a successful build means the document was
written but its cache could not be updated; check cache-directory permissions.
When a new chapter matches a source glob during a watch build, the next poll reloads
the manifest and rebuilds with that chapter. Generated DOCX outputs remain ignored
when the manifest's output name changes.

For interactive use:

    mddocx shell

Every command is also available as `python -m mddocx ...` when the console script is not on
`PATH`.

Conversion warnings are shown in single-file, batch, and interactive mode. Diagnostic report
paths must differ from the input, generated DOCX, and each other.

Run mddocx --help for the complete command reference.

## Tables

GFM pipe tables, consistently aligned fixed-width tables, and complete HTML tables convert to
editable Word tables. HTML table captions, header groups, alignment, line breaks, and merged
cells are supported. HTML footers follow body rows, and `rowspan="0"` merges to the end of
its own row group. TeX delimiters in HTML cell text produce editable equations. Code and link
targets keep their literal text. Extra pipe cells widen the table and produce a diagnostic.
Missing cells are padded. Unsupported HTML tables remain visible as source text with a diagnostic.

## Verify, recover, and watch

    mddocx verify report.md report.docx --json
    mddocx report.md -o report.docx --recover
    mddocx build ./project --recover
    mddocx watch report.md
    mddocx ./reports --recursive --output-dir ./word --jobs 4
    mddocx capabilities --json
    mddocx completions powershell

Verification compares normalized Markdown and DOCX parts offline. It checks ordered body text,
heading levels and bookmarks, hard breaks, list nesting and task status, table cells from
Markdown, CSV/JSON, and detected text layouts, including nested form photo cells, hyperlink
targets, image alt text, native equation structure and source
identifiers and numerals, alignment arrays and matrices, plain and labeled code listings,
footnotes and endnotes, citation text and numbering, bibliography entries and selection,
entry bookmark ranges and DOI/URL links, caption text and numbering instructions, cross-reference targets
and hyperlink switches, chapter counter resets, title/subtitle roles, author and organization
text, date-field instructions, title-page breaks, abstracts, keywords, TOC titles and native field instructions,
native chart types, series names,
categories, cached values, workbook ranges and data cells, and Word section boundaries,
break types, and orientation. It returns **0**
for a match, **3** for differences or incomplete coverage, and **2** for invalid input or
package errors. Visual pagination, algebraic equivalence, drawing content,
and unsupported diagram families or template constructs
require their own checks. The machine-readable
report identifies constructs the verifier cannot compare.
Flowchart checks cover panel order/count, native node/connection descriptions,
editable legends, captions/references, continuation breaks, embedded image bindings,
and raster dimensions/readability. They use the effective section geometry without
rendering an expected image. Each generated PNG carries a semantic binding checked
against the source plan; its Word alternative text describes the panel's nodes and
connections. These checks do not prove pixel-level visual correctness. Re-encoding
an image without its binding metadata produces `VERIFY304`, and other Mermaid
families remain explicitly incomplete scopes.
TOC checks accept Word-updated multi-paragraph fields and body content-control wrappers.
Heading checks read native paragraph and inherited style outline levels, including
declared defaults and custom style names. Invalid or ambiguous used style hierarchies
report incomplete coverage with the affected package part; external styles are not fetched.
Built-in Word Heading levels remain fixed; conflicting stored overrides report incomplete
coverage. When a source heading maps to a different built-in level, conversion uses a
derived style to preserve the mapped appearance and the source hierarchy.
Conversion and verification reject incompatible paragraph-style mappings or required
template style types with `TEMPLATE402`, the template path when available, and remediation.
The missing-style warning policy applies to absent targets; it does not permit using
character or table styles as paragraph styles. Recovery keeps invalid style settings fatal.
Paragraph heading inheritance ignores character/table style bases, as Word does.
Computed TOC entries and page numbers require a separate layout check. TOC fields in
unsupported placements, such as inside tables, report incomplete coverage.
Front-matter checks compare static text and native field instructions. Computed date
and document-property field values, page layout, and pagination require separate checks.

Template checks compare retained paragraphs and table cells, native equation structure,
embedded image bytes, bookmark ranges, and existing footnotes/endnotes. New source notes
and bookmarks account for the template's reserved IDs and names. Header/footer checks
cover retained content, inheritance, configured first paragraphs and field instructions,
first/even visibility, section dimensions, and margins. They also apply to configured
headers and footers without a supplied template. Computed field results and page layout
still need separate checks. Retained template charts/workbooks, tracked changes, VML or
embedded objects, implicit final-section geometry, and ambiguous paragraph-role mappings
remain incomplete scopes and produce `VERIFY304` rather than a full match.

Pass the same layout options you used to convert the file, including
`--auto-landscape-tables`, `--orientation`, and `--page-size` when applicable.
For example, run `mddocx verify report.md report.docx --auto-landscape-tables --json`
for a report converted with automatic landscape tables.
Use the same `--toc`, `--code-line-numbers`, `--code-language-labels`, and `--no-mermaid` switches
when they were used for conversion.
For generated front matter, also pass the same `--title`, `--author`, `--title-page`,
`--subtitle`, `--organization`, `--abstract`, and repeated `--keyword` options.
Equivalent document front-matter settings apply automatically; Python callers should
pass the effective `RenderConfig` to `Compiler.verify`.
For headers and footers, pass the same `--header`, `--footer`, page-number/count, and
first/even-page options used for conversion, along with `--override-template-page-setup`
when applicable.
For citations, pass the same `--bibliography`, `--citation-style`,
`--citation-style-file`, `--bibliography-include`, and `--auto-bibliography` options.
Bibliography and local CSL paths resolve relative to the source directory. Citation
settings in document front matter also apply to verification. Unresolved citation
keys or an unavailable requested CSL style produce incomplete coverage.

Conversion is strict by default under the existing image, math, and diagram policies.
Explicit recovery replaces a malformed chart or data-table declaration or an unsupported
Mermaid diagram with a visible, editable note. Exit **3** means annotated DOCX was written.
Exit **2** means conversion failed before publishing, and an existing DOCX is preserved.
In a batch, a hard failure takes precedence over recovered files in the aggregate exit status.

Python callers can opt in with `Compiler(RenderConfig(recover=True))` and inspect
`result.recovered` and `result.diagnostics`. Call `Compiler(config).verify(source, output)` with
the same rendering settings. `render_many(..., jobs=N)` preserves input order and uses serial
execution with fail-fast or peak-memory profiling.

Single-file watch polls for changes to Markdown and known local dependencies and uses
the same converter as a direct invocation. Existing project watch accepts its directory or
manifest. Shell completions are available for Bash, Zsh, Fish, and PowerShell.

## Python API

    from mddocx import RenderConfig, render, render_string

    render("report.md", "report.docx")

    config = RenderConfig(theme="modern")
    document = render_string("# Generated report\n\nEditable Word content.", config=config)

    with open("generated.docx", "wb") as file:
        file.write(document)

DOCX and DOTX templates are supported. A DOTX is loaded as a document in memory;
the original template stays intact and the output is a regular DOCX. Template
package limits and macro policy are checked even when output validation is disabled.

Templates preserve existing generated style definitions by default. To apply the
selected theme and font settings to those styles, disable that preservation:

    from pathlib import Path
    from mddocx import RenderConfig, render

    config = RenderConfig(
        template=Path("company.docx"),
        theme="report",
        preserve_template_styles=False,
    )
    render("report.md", "report.docx", config=config)

Explicitly mapped company style targets retain their definitions. Text inherits
the fonts and emphasis of preserved or mapped template styles unless caller font
settings override them. Fenced code can inherit the template's code font; inline
code keeps the resolved monospace font. Explicit script fonts and custom fallback
lists continue to apply.

Template sections with omitted page dimensions or margins use Letter dimensions
and one-inch margins, matching the checked Word behavior. Explicit dimensions and
margins, including zero margins, are retained. Disabling page-setup preservation
applies the configured page settings to every template section. Configured headers
and footers also apply across sections; existing content remains when no override
is requested.

The public API is documented in [docs/API_STABILITY.md](https://github.com/TasinAhmed2508/mddocx/blob/main/docs/API_STABILITY.md) and can also be inspected with `mddocx api --json`.
The additive compiler-stage mapping and behavioral changes are documented in
[docs/V2_MIGRATION.md](https://github.com/TasinAhmed2508/mddocx/blob/main/docs/V2_MIGRATION.md).

For callers that need the output, diagnostics, and profiling data together, use the staged-v2
compiler service:

    from mddocx import Compiler

    result = Compiler().compile_string("# Report\n\nInline \\(x^2\\).")
    print(result.success, result.diagnostics, result.stats)
    print(result.layout_plan.tables)

The same service exposes `parse_string`, `parse_file`, `normalize`, `plan`, `render`,
`check_string`, `check_file`, `compile_string`, and `compile_file`, so applications can
inspect canonical AST and layout decisions without duplicating compiler internals.

### AI-generated equations

Common inline forms (`\\(...\\)` and `$...$`), display forms (`\\[...\\]` and `$$...$$`),
and `math`, `latex`, or `tex` fenced blocks are converted to editable Word equations. The
bundled MathJax engine also supports `\ce` reactions and `\pu` units with common chemistry
arrows. Math-like text inside code spans and ordinary code fences is preserved as code, and
common currency forms are preserved as text.

Hyperlink labels retain emphasis, inline code, line breaks, pictures, and native
equations in body text, tables, footnotes, and endnotes. Offline verification checks
linked content and native equation structure along with the link destination.

Declare local macros at the start of the equation that uses them, for example
`\newcommand{\rate}[1]{\frac{#1}{60}}\rate{x}`. Leading `\newcommand` definitions
with positional arguments and an optional first-argument default work with the Python
math engine too. AMS `\genfrac` can produce editable fractions with custom delimiters
and a hidden rule.

When an equation uses syntax that the active math engine cannot convert, mddocx preserves its
source as editable text and emits a `MATH201` warning. Use `--strict-math` when every equation must
be native Word math and conversion should fail on the first unsupported expression. See
`docs/AI_MATH_COMPATIBILITY.md` for the tested compatibility contract.

Run `mddocx math-check document.md` before conversion to see the active math engine and the number
of equations that can be rendered natively. Add `--json` for automation or `--strict` to return
exit code 3 when any equation requires a fallback.

## Language and script support

Markdown and the canonical AST are always Unicode. Script-specific fonts and direction are
applied only to the generated Word XML:

- **Bengali** is detected automatically within mixed-language documents. The default prefers
  `SutonnyMJ` with Bijoy glyph encoding when that font is installed and otherwise chooses an
  installed Unicode Bangla font. Set `RenderConfig.fonts.bengali` or `--bengali-font` to a
  specific font, or use `None` / `--bengali-font none` to keep Unicode without an override.
  Other scripts retain their own font slots. A missing usable font is reported as `FONT301`.
- **Other complex scripts** — Devanagari, Gurmukhi, Gujarati, Oriya, Tamil, Telugu, Kannada,
  Malayalam, Sinhala, Thai, Lao, Tibetan, Myanmar, Khmer, Ethiopic, Mongolian, Syriac, Thaana,
  Arabic, and Hebrew — use the `--complex-script-font` slot. Left-to-right scripts stay LTR.
- **Right-to-left** Arabic and Hebrew paragraphs receive Word bidi direction and right alignment
  automatically (`rtl: auto`), or with `--rtl force` / `--rtl off`. Direction and script fonts
  also apply to the title page, abstract, captions, bibliography, headers, footers, and notes.
- **CJK** text — Chinese, Japanese, and Korean, including extension planes — uses the
  `--east-asia-font` slot.

```bash
mddocx report.md -o report.docx --complex-script-font "Nirmala UI" --east-asia-font "Microsoft YaHei"
mddocx arabic-report.md -o arabic-report.docx --rtl force
```

## YAML front matter

Document settings can be defined at the top of a Markdown file:

    ---
    title: Research Report
    author: Example Author
    theme: academic
    toc: true
    page_numbers: true
    auto_landscape_tables: true
    header: Research Group
    footer: Confidential
    ---

## Report layout

Use `--theme report` for navy headings, more defined heading spacing, and compact tables
with blue headers.
Use `--auto-landscape-tables` to fit wide grids in a landscape section and resume the prior
orientation afterward. For a deliberate section boundary, put
`<!-- sectionbreak orientation=landscape -->` or `<!-- sectionbreak orientation=portrait -->`
on its own line.

Margins must leave a positive content width and height in the selected orientation.
Conversion checks each effective section, including preserved template geometry
and automatic rotation. Invalid margins fail with `CONFIG401` and retain any previous
output, including when recovery is enabled.

Section-scoped captions (`--caption-numbering section`) and equations
(`--equation-numbering section`) follow top-level source headings. They do not require
visible heading numbering, and their native fields retain those numbers after Word
updates them.

### Linked images

For a local filename with spaces, use angle brackets such as
`![Chart](<figures/chart example.png>)`, or URI encoding such as
`![Chart](figures/chart%20example.png)`. Image URI paths are decoded once; encode a
literal percent sign as `%25`. Project includes and watch track the decoded file.

Use `![Description](https://example.org/chart.jpg)` to embed a remote figure. A direct
HTTP(S) image URL on its own line or a standalone link such as
`[Chart description](https://example.org/chart.jpg)` also embeds the referenced image.
Markdown formatting in image labels becomes plain Word alternative text, with TeX source
for math in the label.
An image URL or labeled image link on its own in a Markdown or HTML table cell, footnote,
or endnote embeds a picture that links back to the original URL. Links in prose keep their text.
Append figure attributes to a standalone link to set its size or caption, for example
`[Chart description](https://example.org/chart.jpg) {width=70% caption="Quarterly output"}`.
To make the picture clickable, wrap an explicit image in a Markdown link, as in
`[![Chart description](chart.jpg)](https://example.org/report)`. mddocx embeds the picture
and writes the click destination as a Word hyperlink. This form also works with
document bookmarks, inside table cells, and in footnote and endnote definitions.
For files served from extensionless URLs, use the explicit image syntax. The resource
resolver checks the downloaded content before embedding and uses the configured fallback
if the image is unavailable. Images inside table cells fit within the cell padding.

## Privacy and security defaults

- Bounded public HTTP(S) image resources are allowed by default. Failed figures become
  clickable fallbacks. Other hyperlinks remain links.
- Base64 image data URIs are decoded locally, never sent over the network, and remain subject to
  the configured per-resource size limit and image validation.
- Restrict image downloads to selected hosts with `resources.allowed_domains`.
- Use `--block-remote-resources` for a single noninteractive conversion, or
  `--allow-remote-resources` to override a saved shell block for one render.
- Local resource paths cannot escape the document or project directory.
- Download size, MIME type, redirects, and network destinations are constrained.
- SVG parsing rejects external references and uses hardened XML handling.
- Code blocks and TeX are never executed.
- AI/chat export metadata is removed conservatively before Markdown parsing when enabled.

## Project layout

    mddocx/
    ├── src/mddocx/        # Package source code
    ├── docs/              # User and technical documentation
    ├── dist/              # Local build output, when generated
    ├── .github/workflows/ # CI and release automation
    ├── pyproject.toml     # Package metadata and build configuration
    └── README.md          # Project overview and usage guide

## Documentation

Detailed documentation is available in the docs directory, including compatibility, API stability, interactive CLI, charts and data, AI export metadata, accessibility, and extensions.

See the [1.4.3 release notes](https://github.com/TasinAhmed2508/mddocx/blob/main/docs/RELEASE_NOTES_1.4.3.md)
for install diagnostics, collision safety, and equation-engine reporting, the
[1.4.0 release notes](https://github.com/TasinAhmed2508/mddocx/blob/main/docs/RELEASE_NOTES_1.4.0.md)
for multilingual script coverage, and the existing
[1.3.0 release notes](https://github.com/TasinAhmed2508/mddocx/blob/main/docs/RELEASE_NOTES_1.3.0.md)
for resilient resources, smart equations, academic references;
[1.2.4 release notes](https://github.com/TasinAhmed2508/mddocx/blob/main/docs/RELEASE_NOTES_1.2.4.md)
cover Base64-image, AI-math, compiler, layout, security-policy, and migration summary.

The compiler stages and system architecture are described in
[docs/ARCHITECTURE.md](https://github.com/TasinAhmed2508/mddocx/blob/main/docs/ARCHITECTURE.md).
The machine-readable supported feature contract is
[src/mddocx/feature-matrix.json](https://github.com/TasinAhmed2508/mddocx/blob/main/src/mddocx/feature-matrix.json).

The forward plan for usability, performance, and defect prevention is
[docs/ROADMAP.md](https://github.com/TasinAhmed2508/mddocx/blob/main/docs/ROADMAP.md), including the known warts and open quality gaps.

The machine-readable fidelity contract is `src/mddocx/feature-matrix.json`; every listed feature links
its accepted syntax, canonical AST, native Word representation, diagnostic behavior, host status,
and tracked regression evidence.

The complete staged engineering program is preserved in
`docs/FIDELITY_FIRST_V2_PLAN.md`; progress and compatibility notes remain additive until a
qualified 2.x release is ready.

Microsoft Word 365 release qualification, including the reusable Windows automation script, is
documented in `docs/WORD365_QA.md`.

## Releases

Release builds are generated by GitHub Actions. Each versioned release publishes the wheel and source archive as downloadable GitHub Release assets.

- [Latest release](https://github.com/TasinAhmed2508/mddocx/releases/latest)
- [All releases](https://github.com/TasinAhmed2508/mddocx/releases)
- [All version tags](https://github.com/TasinAhmed2508/mddocx/tags)
- [PyPI package](https://pypi.org/project/mddocx-native/)

## License

Released under the [MIT License](LICENSE).

### Bangla document forms and scanned-document transcriptions

The default theme detects Bangla alongside other languages. The optional legacy
`--theme bengali-document` remains available for compact documents (10 pt, single spacing).
When SutonnyMJ is installed, Unicode-to-Bijoy encoding is applied only to Word XML. The output contains editable
Word tables and can be imported into Google Docs. Google Docs may substitute fonts
and reflow pages; verify the imported document before relying on page fidelity.

Plain `text` fences with a box-drawn photo placeholder, at least five labelled
fields, and paired pipe-separated address columns render as native form tables.
Plain-text three-column tables with at least two dashed row separators render as
native tables; continuation lines within a ruled row stay in the same cells.
Programming language fences remain code. Unsupported layouts remain literal code.

Numeric Gemini `[cite: 1]` export tokens outside code are removed by default.
Citation-suffixed matching closing fences are repaired so following paragraphs
are parsed correctly. `--ai-metadata keep` preserves the numeric markers
as text after the repaired closing fence. Markers inside fenced or inline code
remain literal. The converter preserves transcribed values; it does not infer
missing cells or correct discrepancies against a scanned reference.

For layouts that require merged cells, use an explicit `layout-table` YAML fence.
Rows must have equal numbers of string cells; widths are positive relative weights.
Merge coordinates are zero-based `[row, column]` pairs with inclusive endpoints.
Covered cells must be empty, and merge rectangles cannot overlap. This preserves
content and makes scan-specific structure explicit rather than guessing from text.
`mddocx verify` checks the grid, merged spans, and cell text in the resulting Word table.

````markdown
```layout-table
widths: [15, 37, 7, 41]
rows:
  - [Floor, East, West, ""]
  - [Roof, Terrace, "", Owner]
  - [First, Owner, Stairs, Owner]
  - [Ground, Owner, "", Owner]
merges:
  - from: [0, 2]
    to: [0, 3]
  - from: [1, 1]
    to: [1, 2]
  - from: [2, 2]
    to: [3, 2]
```
````

The source Markdown and compiler AST always retain Unicode Bangla. Install
SutonnyMJ on the machine used to open or export DOCX; the font is not bundled.
Mixed English text retains a Latin font. Bijoy-encoded DOCX text depends on
SutonnyMJ and does not have Unicode Bangla copy/search semantics. The PDF
preview provides the intended visual result. `RenderConfig.fonts.bengali`
defaults to `auto`; set it to a Unicode font for Unicode output, or `None`
to disable this output pass. Bijoy conversion uses the pinned MPL-2.0
[bijoy2unicode library](https://github.com/Mad-FOX/bijoy2unicode), with padding
for its end-of-word lookahead and a SutonnyMJ-compatible la-phala glyph fix.
