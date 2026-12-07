# Roadmap: usability, performance, and defect prevention

This plan covers two things that belong together: features that make mddocx easier and
faster for users, and the engineering work that keeps defects out. Priorities are P1
(next milestone), P2 (following), P3 (later). Sizes are rough: **S** ≈ a day, **M** ≈ a
week, **L** ≈ a multi-week program.

Every item lists an acceptance criterion, because a roadmap without a definition of done
is a wish list.

## Implementation status

- **Included in 1.5.2:** the full maintained Python source review covers
  129 files. Fixes preserve code examples, mixed HTML text/images and template
  charts/comments; align staged/project plugin behavior; bound Mermaid canvases;
  correct nested list starts and Word numbering-root order; and strengthen
  metadata, accessibility, link and visual-page checks. All 13 final-commit CI jobs
  pass; both exact archives pass 802 installed regressions and all seven independent
  reference verifications. A two-page proof from the installed wheel passes in Word.
  The [stable GitHub release](https://github.com/TasinAhmed2508/mddocx/releases/tag/1.5.2)
  is Latest, with public archive/report/checksum/video downloads verified. See the
  [maintenance review](MAINTENANCE_AUDIT_1.5.md#whole-source-review-after-151).
- **Included in 1.5.1:** HTML cell paragraph boundaries and native linked paragraphs,
  preserved callout titles, consistent multilingual label/definition handling and
  corrected physical RTL placement in Word. TeX comments, roman declaration scope
  and basic-engine derivative primes retain their meaning; known invalid-script
  errors cannot be silently reinterpreted by another engine. Raster metadata,
  international image URLs and interrupted HTTP bodies follow the shared image
  policies. Older AST/project caches rebuild once. The
  [stable GitHub release](https://github.com/TasinAhmed2508/mddocx/releases/tag/1.5.1)
  contains both exact qualified archives and checksums. All 13 release-commit CI
  jobs pass, and both archives pass 474 installed regressions in fresh environments.
  Focused native Word output confirms the corrected table/callout/RTL behavior.
  Broader manual review and unsupported verification scopes remain open.
- **Included in 1.5.0:** source-ordered citations and note numbering, distinct bibliography
  bookmarks, safe text-only citations without a bibliography, and offline citation/
  bibliography, native TOC, title-page, abstract, and keyword verification with matching
  CLI settings, plus preservation of inherited template header/footer content when
  overrides create separate section stories, and native heading hierarchy with
  mapped or preserved template styles, including derived styles for mappings to a
  different built-in Word heading level. Native outline verification reads paragraph
  properties, style inheritance, declared defaults, and Word's fixed built-in levels.
  Expected-template validation now rejects incompatible style types with
  source-located diagnostics before rendering or offline comparison. Paragraph
  headings ignore outline properties on character/table style bases as Word does.
  Margin validation follows the effective page orientation and rechecks actual
  sections, including template geometry and automatic landscape tables.
  Verification now includes retained template body content, notes, reserved names,
  native math/image payloads, and configured or inherited header/footer stories and
  section geometry. Unsupported template constructs retain explicit incomplete
  coverage. Flowchart planning and independent structural checks now include panel
  sequence/bindings, native semantic descriptions, editable legends and captions;
  raster visual correctness and other Mermaid families need separate evidence.
  The [stable GitHub release](https://github.com/TasinAhmed2508/mddocx/releases/tag/1.5.0)
  includes both qualified archives, the qualification report and checksums. All 13
  final CI jobs passed and all seven reference cases verify within their documented
  structural scope. See the 1.5.0 changelog
  and the citation review in [the maintenance audit](MAINTENANCE_AUDIT_1.5.md).
- **Published in 1.4.3:** shared Markdown and AST rendering, single-pass inspection of
  validated XML parts, atomic DOCX and cache writes, and per-file project source limits.
- **Included in 1.5.0rc6:** cross-document dependency collision protection,
  complete failure/aggregate diagnostic reports, consistent template style/font
  inheritance, rich linked content with native math, bounded code-highlight ranges,
  typed AST-cache round trips, malformed-link isolation, missing template geometry,
  shared validated DOCX/DOTX loading, and project input-version checks before
  publication with automatic watch retries, complete file/project/shell watch
  discovery, and atomic shell state/configuration writes. Published as a
  [GitHub prerelease](https://github.com/TasinAhmed2508/mddocx/releases/tag/1.5.0rc6).
  See the current evidence
  and remaining qualification in [the maintenance review](MAINTENANCE_AUDIT_1.5.md).
- **Included in the 1.5 prereleases:** structural corpus and field lint, offline verification,
  opt-in recovery, aggregate project input limits, single-file watch, batch workers,
  capabilities, completions, bounded MathJax batching, OOXML ordering checks,
  source-located front-matter errors, and accessibility diagnostics.
  See [performance results](PERFORMANCE.md).
- **Included in 1.5.0rc3:** the Report theme, native portrait and landscape transitions,
  merged-table and image-link improvements, and expanded native math and verification coverage.
  See the [changelog](../CHANGELOG.md#150rc3).
- **Included in 1.5.0rc4:** faster long-report conversion, verification of Word numbering
  instructions and native chart data, and preservation of chart ranges and missing points.
  Invalid numeric chart inputs produce source-located diagnostics. See the
  [changelog](../CHANGELOG.md#150rc4).
- **Included in 1.5.0rc5:** repaired image-cache entries, decoded local image paths,
  preserved malformed-table text, template bookmark reservation, correct cached references,
  native Word section counters, equation cell widths, and nested caption/list handling.
  Older normalized AST caches rebuild once. These fixes are published in the
  [GitHub prerelease](https://github.com/TasinAhmed2508/mddocx/releases/tag/1.5.0rc5);
  the rc4 archives are unchanged. Qualification evidence and limits are in
  [the maintenance review](MAINTENANCE_AUDIT_1.5.md).
- **Planned:** broader verification coverage, an expanded optional visual corpus, and the
  compatibility work for 2.x. Strict conversion remains the default with opt-in recovery.

## Part 1 — Usability and performance for users

| # | Item | Priority | Size | Acceptance criterion |
|---|---|---|---|---|
| U1 | `python -m mddocx` parity with the console script | done | S | `python -m mddocx --version` and every subcommand work; guarded by `tests/test_release_contract.py` |
| U2 | Shell completions: `mddocx completions bash\|zsh\|fish\|powershell` | P1 | S | Generated scripts complete subcommands and flags; one test per shell |
| U3 | Single-file watch mode: `mddocx watch document.md` (project watch already exists) | P1 | M | Rebuild on change in under one second for a 100-section document, debounced, reusing `mddocx cache` and project fingerprints |
| U4 | Word-native change report: `mddocx diff old.docx new.docx` | P1 | M | Structural report of headings, tables, equations, notes, images, references, and chapters added/removed/changed, built on `inspection.py`; supports `--json` |
| U5 | Machine-readable catalog: `mddocx capabilities --json` | P1 | S | Emits the feature matrix, every diagnostic code with severity and remediation, and supported config keys, generated from source so it cannot drift |
| U6 | Parallel batch conversion: `--jobs N` for `render_many` | P2 | M | 4× throughput on a 20-document project with byte-identical output to serial rendering |
| U7 | Incremental math cache across runs | P2 | M | LaTeX→OMML results cached on disk and reused between invocations; `doctor` reports cache health |
| U8 | Markdown dialect profiles: `--profile gfm\|commonmark\|ai\|academic` | P2 | M | One flag reproduces the documented config bundles; profiles are covered by fixtures |
| U9 | Accessibility assistant: alt-text suggestions + missing-alt report | P2 | M | `mddocx accessibility --suggest` proposes alt text from caption/title/context and lists every image missing it |
| U10 | Chart coverage: stacked, area, combo, secondary axes for bar and line | P2 | L | New types render editable ChartML with embedded workbook and pass the chart conformance corpus |
| U11 | Tagged PDF export path | P3 | L | Documented pipeline that preserves heading structure and image alt text; the documented path must not require an office suite, so it either writes the PDF structure directly or documents an optional external converter as an explicit opt-in, never as a requirement |
| U12 | Block-surface plugin API v2 | P3 | L | Third-party surfaces receive a typed host contract instead of the raw renderer; documented in `EXTENSIONS.md` |
| U13 | Rename the internal `mddocx/render` package | P3 | M | Removes the name collision with the public `render()` function (see Known warts), with a compatibility shim for one release |

## Part 2 — Defect prevention

Today's bug hunt (section-scoped caption counters, bookmark placement, the missing
`__main__`) found three defects that no test covered. The items below convert each class
of defect into a build failure rather than a user report.

| # | Item | Priority | Size | Acceptance criterion |
|---|---|---|---|---|
| Q1 | OOXML schema-order validation | done | M | `mddocx inspect --strict` and render-time validation reject out-of-sequence paragraph, run, table, cell, section, style, and numbering children (`DOCX422`); regression tests reproduce the 1.4.0 bookmark defect, and every shipped fixture renders clean. Bookmarks that straddle paragraph boundaries are deliberately not reported: Word bookmarks a multi-paragraph range as an ordinary edit, so failing on it would reject valid templates |
| Q2 | Field-code lint with an allow-list | P1 | S | A test fails if any emitted `w:instrText` uses an unknown switch or a control character; the allow-list lives next to `ooxml/fields.py` |
| Q3 | Golden render corpus in CI | P1 | M | `tests/fixtures/golden/` stores hashes for the 18-document corpus, with `--update-goldens`; the suite fails on unintended output changes |
| Q4 | Differential refactor harness in `scripts/` | P1 | S | `scripts/differential_render.py` renders the corpus with the checked-out and the previous revision and reports differences; CI runs it when `src/mddocx/render/**` changes |
| Q5 | Fuzz and property tests (Hypothesis) | P2 | M | Generated documents always render, always pass `validate_docx_package`, and render byte-identically twice; no unexpected exception in 10k cases. Defined by the conversion-resilience guarantee: no generated input may reach the ladder's dead end ([RESILIENCE_PLAN.md](RESILIENCE_PLAN.md), Part 4) |
| Q6 | Type-completeness ratchet | P2 | L | `DocxRenderer` state is typed, surfaces take a `RendererHost` protocol, `mddocx.render` joins the mypy subset, and the package-wide error count is recorded in a budget file that may only shrink |
| Q7 | Coverage gate and mutation testing | P2 | M | Branch coverage ≥ 90% for `mddocx/ooxml` and `mddocx/render`; mutation score ≥ 80% for `fields.py`, `tables.py`, `notes.py` |
| Q8 | Generated diagnostics catalog | P2 | S | `docs/DIAGNOSTICS.md` is generated from source; a test fails on a duplicated or undocumented code |
| Q9 | Error-path matrix | P2 | M | One test per diagnostic code asserting code, severity, and remediation text; a coverage report lists codes without a test |
| U14 | Pre-commit hooks and nightly stress | P2 | S | Hooks run ruff, ruff-format, the mypy subset, and the fast tests; a nightly job renders a 500-section, 5 MB document within the benchmark budget |
| Q10 | Visual regression expansion | P3 | L | Curated layout corpus with documented tolerances, checked nightly against at least one real renderer. This is an optional maintainer cross-check and never a user requirement or the primary fidelity gate: the dependency-free fidelity self-check in [RESILIENCE_PLAN.md](RESILIENCE_PLAN.md) (R12) is the gate, and the visual job reports *not run* rather than a pass when no renderer is installed |
| Q11 | Security fuzz for the resource resolver | P3 | M | Property tests for path traversal, redirect chains, MIME mismatches, decompression bombs, and size limits |

## Part 3 — Known warts and deferred work

Recorded so they are decisions rather than surprises. Only W1 and W2 are defects; the
rest are structural debts.

| # | Item | Status |
|---|---|---|
| W1 | Section-scoped figure/table/listing reset fields carried a carriage return instead of the Word `\r` switch, so counters never restarted | fixed |
| W2 | Heading and caption bookmarks were written before `w:pPr`, violating the `CT_P` sequence | fixed |
| W3 | `figures.add_image_path` swallows every exception while attaching alt text, so an accessibility failure can pass silently | fixed on the integration branch (`A11Y202`) |
| W4 | `mddocx.render` as an attribute is the public `render()` function, shadowing the internal subpackage; `import mddocx.render` therefore surprises tooling | planned (U13) |
| W5 | Package-wide mypy reports 321 errors; CI checks only an 11-file subset | planned (Q6) |
| W6 | `RenderConfig` values set through front matter are assigned without validation of literal types (`api.py`, `project.py`) | planned (Q6) |
| W7 | Reserved: `docs/FIDELITY_FIRST_V2_PLAN.md` remains the source of truth for the staged 2.x program | tracked there |

## Milestones

1. **1.5.0 — defect prevention first.** Ship today's fixes with Q1–Q4: schema-order
   validation, field-code lint, the golden corpus, and the differential harness. This is
   the release that makes the 1.4.x fidelity guarantees self-checking.
2. **1.6.0 — author experience.** U2, U3, U4, U5: completions, single-file watch, the
   native change report, and the machine-readable catalog.
3. **1.7.0 — scale and quality ratchet.** U6, U7, U9, Q5–Q9: parallel and incremental
   builds, accessibility assistance, fuzzing, typed surfaces, coverage and mutation gates.
4. **2.x — platform work.** U10–U13 and Q10–Q11: chart breadth, tagged PDF, the typed
   plugin boundary, the subpackage rename, and visual/security hardening.

## How to use this document

- Check the local checkout name when starting roadmap work and after every version bump.
  Use `mddocx-<version>` with the exact version in `pyproject.toml`, including prerelease
  suffixes. When a rename is needed, verify Git at the new path. See [workspace conventions](../AGENTS.md).
- Each PR addresses one row and states its acceptance criterion in the description.
- New rows go in the table rather than into issue text, so the plan stays readable and
  reviewable in the repository.
- The guaranteed-output program (the fallback ladder that lets a document convert when one
  element or one internal defect fails) is planned separately in
  [RESILIENCE_PLAN.md](RESILIENCE_PLAN.md), because it changes behaviour and exit codes on
  inputs that fail today and so needs its own decisions. Its fixtures are the concrete form of
  Q5 and Q9.
- When an item ships, move the row into `CHANGELOG.md` and delete it here; this file is a
  plan, not a history.
