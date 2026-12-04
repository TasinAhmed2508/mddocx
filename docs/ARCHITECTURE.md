# How mddocx works

mddocx is a Markdown-to-Word compiler. It converts content into native Word
elements instead of taking a screenshot or flattening the document. Equations
remain editable OMML, charts remain editable ChartML with an embedded workbook,
and headings, lists, tables, notes, references, and images remain structured.

```mermaid
flowchart TD
    A["Markdown input<br/>file, string, project, or AI output"]
    B["Clean and prepare<br/>metadata, math delimiters, security limits"]
    C["Parse Markdown<br/>CommonMark/GFM + mddocx extensions"]
    D["Canonical document model<br/>headings, text, lists, tables, math, media"]
    E["Normalize and validate<br/>stable IDs, hierarchy, source diagnostics"]
    F["Plan layout<br/>widths, sections, landscape tables, pagination intent"]
    G["Render native Word content<br/>styles, OMML, DrawingML, ChartML, fields, notes"]
    H["Build DOCX package<br/>XML parts, relationships, metadata"]
    I["Validate and test<br/>structure, security, accessibility, reproducibility"]
    J["Editable Microsoft Word document"]

    A --> B --> C --> D --> E --> F --> G --> H --> I --> J

    E -. "warnings and errors" .-> K["Stable diagnostics<br/>code, severity, file, line, explanation"]
    G -. "unsupported equation fallback" .-> K
    I -. "validation failure" .-> K
```

## Component architecture

```mermaid
flowchart LR
    subgraph Entry["User entry points"]
        CLI["CLI"]
        SHELL["Interactive shell"]
        API["Python API"]
        BATCH["Batch / project mode"]
    end

    subgraph Core["Typed compiler services"]
        ACQ["Source acquisition"]
        PARSER["Markdown parser"]
        AST["Canonical AST"]
        NORM["Normalizer + semantic index"]
        PLAN["Layout planner"]
    end

    subgraph Output["Native Word backend"]
        CTX["Typed render context"]
        MATH["OMML math renderer"]
        MEDIA["Resource resolver + DrawingML"]
        DOCX["OOXML package finalizer"]
        VALIDATE["Structural / accessibility validation"]
    end

    CLI --> ACQ
    SHELL --> ACQ
    API --> ACQ
    BATCH --> ACQ
    ACQ --> PARSER --> AST --> NORM --> PLAN --> CTX
    CTX --> MATH --> DOCX
    CTX --> MEDIA --> DOCX
    CTX --> DOCX --> VALIDATE
```

## Image-resource decision flow

```mermaid
flowchart TD
    SRC["Markdown image source"] --> KIND{"Source kind?"}
    KIND -->|"data:image/...;base64"| DATA["Preflight encoded size"]
    DATA --> DECODE["Strict Base64 decode"]
    DECODE --> MIME["Validate declared MIME and actual image"]
    KIND -->|"Local path"| CONTAIN["Resolve beneath document/project root"]
    CONTAIN --> MIME
    KIND -->|"HTTP(S) image syntax"| PREF{"Remote resources allowed?"}
    PREF -->|"No"| R201["RESOURCE201 with remediation"]
    PREF -->|"Yes"| HOST["Validate scheme, host, DNS and redirects"]
    HOST --> SIZE["Stream with hard size limit"]
    SIZE --> MIME
    MIME --> FORMAT{"Word-compatible raster?"}
    FORMAT -->|"PNG/JPEG/GIF/BMP/TIFF"| EMBED["Embed native DrawingML"]
    FORMAT -->|"WebP/SVG enabled"| CONVERT["Hardened local conversion"]
    CONVERT --> EMBED
    EMBED --> FIT["Preserve aspect ratio and fit usable page width"]
    FIT --> ALT["Attach alt text / decorative metadata"]
```

The `data:` branch is always local and never consults the network preference. Public HTTP(S) is
allowed by the library and ordinary CLI by default. On the first interactive-shell launch, the
user can choose to block it; the shell stores only that boolean preference. Even when HTTPS is
allowed, private/reserved addresses, unsafe redirects, invalid MIME types, oversized downloads,
and external SVG references remain blocked. Non-image responses and acquisition failures become
clickable figure fallbacks unless strict-image mode is selected; ordinary links never enter this flow.

## Module ownership

Each concern has exactly one owner, and data flows one way: configuration and text come in,
WordprocessingML goes out.

| Concern | Owner | Depends on |
|---|---|---|
| Which script is this text? | [`scripts.py`](../src/mddocx/scripts.py) | Unicode data only |
| Which font does each slot use? | [`styles/fonts.py`](../src/mddocx/styles/fonts.py) | `config`, `styles/themes.py` |
| How is a run or paragraph written to Word XML? | [`ooxml/text.py`](../src/mddocx/ooxml/text.py) | `scripts`, `python-docx` XML helpers |
| How is a package part registered? | [`ooxml/package.py`](../src/mddocx/ooxml/package.py) | `zipfile`, `lxml` |
| How is a note part built? | [`ooxml/notes.py`](../src/mddocx/ooxml/notes.py) | Shared inline renderer, Word part relationships |
| What geometry applies when a template omits page attributes? | [`ooxml/sections.py`](../src/mddocx/ooxml/sections.py) | Word-compatible defaults shared by rendering and template inspection |
| How are DOCX and DOTX templates opened? | [`templates.py`](../src/mddocx/templates.py) | Validated input bytes, parsed content types, `python-docx` |
| In what order may Word elements appear? | [`ooxml/sequence.py`](../src/mddocx/ooxml/sequence.py) | `lxml`, `python-docx` XML helpers |
| Where does a document depart from that order? | [`schema_order.py`](../src/mddocx/schema_order.py) | `ooxml/sequence.py`, `lxml` |
| Who decides direction and applies policy? | [`render/renderer.py`](../src/mddocx/render/renderer.py) | all of the above |

Flow: `RenderConfig + ThemeSpec → FontSlots`; `text → scripts → (font slot, direction)`;
`(font slot, direction) → ooxml/text.py → w:r / w:p`. Notes use the shared inline renderer and
attach their picture and hyperlink relationships before package serialization.
Hyperlink labels use the same inline engine as their surrounding paragraph. The
renderer moves the resulting runs, pictures, and native math into the hyperlink
container instead of flattening labels to text. Verification derives expected
linked content recursively and reads the package independently.

Every element mddocx builds by hand is placed by `ooxml/sequence.py` — `insert_ordered()` for a
new element, `get_or_add()` for the one child the schema allows — so no writer needs to know a
sequence. `schema_order.py` reads the same tables to report departures from a parsed package,
which `inspection.py` surfaces and `validation.py` turns into `DOCX422`.

The block renderer is split the same way: [`render/renderer.py`](../src/mddocx/render/renderer.py)
holds the per-render state, the `render()` sequence, the `_render_block` dispatch table, the inline
engine, and the text/direction policy. Every Word surface is a module in the same package whose
functions take the live renderer:

| Surface | Owner | Depends on |
|---|---|---|
| Template loading, core properties, field updates | [`render/document_setup.py`](../src/mddocx/render/document_setup.py) | `docx`, `templates`, `sections` |
| Page geometry, margins, orientation | [`render/sections.py`](../src/mddocx/render/sections.py) | `docx`, `headers_footers` |
| Headers and footers | [`render/headers_footers.py`](../src/mddocx/render/headers_footers.py) | `ooxml/fields.py` |
| Title page, abstract, table of contents | [`render/front_matter.py`](../src/mddocx/render/front_matter.py) | `ooxml/fields.py`, `ooxml/text.py` |
| Headings, paragraphs, quotes, callouts, definition lists, flow breaks | [`render/text_blocks.py`](../src/mddocx/render/text_blocks.py) | `ooxml/fields.py`, `lists`, `sections` |
| Bullets, ordered lists, task items | [`render/lists.py`](../src/mddocx/render/lists.py) | `ooxml/numbering.py`, `ooxml/tasks.py` |
| Tables, widths, landscape planning | [`render/tables.py`](../src/mddocx/render/tables.py) | `layout.py`, `ooxml/utils.py`, `citations`, `sections` |
| Imported data tables and data-path containment | [`render/data_tables.py`](../src/mddocx/render/data_tables.py) | `data.py`, `citations`, `tables` |
| Charts and ChartEntry validation | [`render/charts.py`](../src/mddocx/render/charts.py) | `ooxml/charts.py`, `data.py`, `data_tables`, `citations` |
| Images, Mermaid diagrams, figure placement | [`render/figures.py`](../src/mddocx/render/figures.py) | `resources`, `ooxml/fields.py`, `citations` |
| Fenced code and listing captions | [`render/code_blocks.py`](../src/mddocx/render/code_blocks.py) | `diagrams`, `text_layout.py`, `figures`, `citations` |
| Block math and numbered equations | [`render/math_blocks.py`](../src/mddocx/render/math_blocks.py) | `ooxml/fields.py`, `tables` |
| Captions, cross-references, bibliography | [`render/citations.py`](../src/mddocx/render/citations.py) | `ooxml/fields.py`, `references.py` |

The rules that keep the structure from drifting:

- Rendering and template inspection share `templates.load_template`. Input checks run
  independently of the output-validation switch. The loader opens the exact byte snapshot
  it validated and reuses parsed content types to change DOTX main-part type in memory.
  Output is a document package, matching the
  [Word file-type requirement](https://learn.microsoft.com/en-us/office/open-xml/general/how-to-create-a-package).
- Script classification stays free of Word, OOXML, and configuration knowledge.
- The font rule — explicit configuration, then the configured fallback list, then the theme
  font — is defined once in `styles/fonts.py`. Word styles and document runs both read
  `FontSlots`, so they cannot disagree about a script's font.
- Generated title, abstract, and bibliography headings retain their paragraph style's
  Latin font while the shared text policy applies script slots and direction.
- Canonical styles use one preservation policy in `styles/default.py`. With template
  preservation disabled, their paragraph/run properties are refreshed before the theme
  is applied. Explicit mapped style targets remain owned by the template.
- Runs inherit preserved or mapped template fonts unless body/code/script-font or custom
  fallback settings explicitly override them. Mapped-style ancestry is cached per render;
  active extensions bypass the cache because they can change styles. Fenced code inherits
  the template's code font, while inline code uses the resolved monospace font.
- Direction policy (`off`, `auto`, `force`) lives in the renderer. The XML layer only writes
  the decision it is given.
- Template inspection and section rendering share missing-geometry defaults. Only absent
  values are filled; explicit zero margins remain zero. Document setup configures every
  existing section so page/header/footer overrides also reach appended content.
- Footnotes and endnotes are one implementation parameterized by `NotePart`. A new note kind
  extends that spec rather than adding a module.
- Every added package part goes through `ooxml/package.py`, so content types and relationships
  are registered consistently.
- Text surfaces created outside the block renderer (title page, abstract, TOC title, captions,
  bibliography, headers, footers) call `renderer._apply_text_policy` so they inherit the same
  font slots and direction as body content.
- Block surfaces are renderer-taking functions (`render_table(renderer, node)`), not classes or
  mixins. They never build render state and never call `render()`; the renderer is the only
  orchestrator and the only owner of the dispatch table.
- Surface modules import each other only along the edges in the table above:
  `document_setup → sections`, `sections → headers_footers`, `text_blocks → lists, sections`,
  `tables → sections`, `data_tables → tables`, `charts → data_tables`,
  `code_blocks → figures`, and `math_blocks → tables` (the borderless-table helper).
  Numbered-reference presentation — captions, cross-references, bibliography — is shared
  through `citations` rather than re-implemented per surface.
  `render/renderer.py` may import every surface; no surface imports `renderer.py` at runtime
  (only under `TYPE_CHECKING` for annotations), which keeps the package acyclic.
- `render/renderer.py` stays the orchestrator: `tests/test_render_module_boundaries.py` fails
  if it grows past 700 lines or loses the shared entry points
  (`_style`, `_configure_run`, `_apply_text_policy`, `_render_inlines`).

## Stages

1. **Clean and prepare** removes high-confidence AI/chat export metadata,
   recognizes equation syntax commonly emitted by ChatGPT, Claude, Gemini, and
   other LaTeX-producing systems, protects code and currency text, and applies
   input/resource limits.
2. **Parse** converts CommonMark/GFM and documented mddocx extensions into a
   canonical AST. The parser does not execute Markdown, TeX, code, or remote
   resources.
3. **Normalize and validate** removes parser quirks, coalesces text, normalizes
   math, assigns stable heading identifiers, checks hierarchy and table shape,
   and records source-located diagnostics.
4. **Plan layout** makes page-sensitive decisions before OOXML is written. For
   example, a wide table can receive a deterministic landscape section and the
   following content can return to portrait orientation.
5. **Render** maps the AST to editable Word structures: MathJax-validated OMML equations,
   DrawingML images, ChartML charts, Word numbering, fields, bookmarks,
   footnotes/endnotes, citations, headers, footers, and tables.
6. **Finalize and validate** scrubs generated metadata when configured,
   produces deterministic package parts, checks relationships, XML safety, and
   the WordprocessingML content-model element order — the sequences are owned by
   `mddocx.ooxml.sequence`, which the writer surfaces use through
   `insert_ordered()` and `get_or_add()`, and the departure check lives in
   `mddocx.schema_order` — and exposes structural, accessibility, performance, and
   Word 365 qualification checks. Every one of these runs in-process; no office
   application is involved in producing or checking a document.

The v1 façade (`render`, `render_string`, and `MarkdownWord`) remains available.
The staged `Compiler` additionally exposes parse, normalize, plan, render, check,
and compile operations with typed results and diagnostics.

Project builds scope local input versions with a context variable. Readers record
the bytes actually consumed, CSV remains streamed, and local images use temporary
snapshots retaining their original basenames. Before publication, the builder
compares those versions with disk and rejects changed or mixed reads as `PROJECT830`.
The previous DOCX and cache remain intact; project watch retries automatically.
Cache fingerprints include the effective manifest values and missing dependencies,
and cached diagnostics survive an up-to-date build. Unverified existing dependencies
disable cache publication. Remote-resource freshness follows the resolver's separate
cache policy. A cache-write failure after DOCX publication becomes a `CACHE403`
warning, preserving the valid output rather than reporting a failed conversion.

The supported construct contract is maintained in
[`feature-matrix.json`](../src/mddocx/feature-matrix.json). Word 365 is the primary output
authority. No office application takes part in a conversion or in any automated
check: the pipeline verifies its own package in-process, which is what lets the
fidelity contract hold on a machine that has no office suite installed. A page-render
cross-check exists for maintainers as an optional, secondary signal, and the plan for
reducing even that reliance is [RESILIENCE_PLAN.md](RESILIENCE_PLAN.md).
