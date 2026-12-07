# Maintenance review through 1.5.2

The maintained Python source review and 1.5.2 qualification are complete. A passing
suite proves the covered cases, not the absence of defects throughout the library.
The review follows the user entry points
through parsing, normalization, layout, resource acquisition, rendering, validation,
and publication. The completed 1.4.3 review is recorded separately in
[MAINTENANCE_AUDIT_1.4.3.md](MAINTENANCE_AUDIT_1.4.3.md).

## Current evidence

| Area | Evidence and limits |
| --- | --- |
| Product explainer | The current local video is 75 seconds, 1920 by 1080, 30 fps, with English narration and an actual Word-rendered Bangla/English report. It demonstrates native equations, merged tables, repeated headers, portrait/landscape transitions, and image syntax. Contact-sheet/keyframe inspection, full decode, playback and seeking passed; final evidence and limits appear in the stable-publication section below. |
| Report appearance | The Report theme and its heading and table behavior are covered in `tests/test_table_and_setup_rc2.py`. Optional page rendering remains separate from structural verification. |
| Editable equations | `tests/test_equation_conformance_corpus.py` checks 250 deterministic cases across ten families separately through the basic Python engine and bundled MathJax, asserting the selected engine. It checks native OMML structure and semantic validation. This is evidence for the corpus, not unrestricted TeX compatibility. |
| Direct image links | `tests/test_resilient_resources.py` covers body, table, note, and linked images, repeated URLs, failures, and links that must not trigger a download. |
| Local image URI paths | A shared decoder handles spaces, Bangla filenames, and literal escaped percent signs once. Tests check embedded bytes, decoded dependencies, watch rebuilds, project include rebasing, cache invalidation, output collision protection, containment, and invalid-path diagnostics. Project AST paths are re-encoded after rebasing so a second stage does not decode percent signs twice. |
| Persistent image cache | Invalid and oversized entries are refetched and atomically repaired. SVG/WebP settings and SVG resolution participate in cache keys. The repaired body-and-table fixture produces identical DOCX bytes and verifies offline. |
| Malformed HTML tables | Non-whitespace text outside cells or captions is preserved as source text with `TABLE202`. Six previously silent losses and a valid whitespace case have regression coverage. |
| Template bookmarks | `tests/test_template_bookmarks.py` covers reserved names and IDs in bodies, headers, footers, footnotes, and endnotes, with output validation enabled and disabled. It checks generated REF instructions, internal links, and start/end IDs. |
| Cached caption numbers | `tests/test_caption_numbering.py` covers anonymous captions, five block types, both caption positions, document/section numbering, native/static references, title policy, and recovery. Captions count actual emissions. Forward reference caches are refreshed before serialization. Offline verification detects edited cached caption and reference values. |
| Native Word section numbers | Source heading counters replace a dependency on visible heading numbering. Word 16.0 updates controlled table and equation documents to 1.1 and 2.1 with correct forward references, with heading numbering enabled and disabled. Hidden counters initialize lazily, preserving the first wide table's landscape section. |
| Equation alignment | Numbered equation cell preferred widths now match their 88/12 table grid. Native Word drawings were inspected with heading numbering enabled and disabled; formulas occupy the intended formula region and numbers remain at the right margin. |
| Explicit document identifiers | The normalizer reserves explicit IDs before allocating automatic heading IDs, using the shared AST walker instead of a second traversal implementation. Focused cases cover later targets, suffix collisions, repeat normalization, and reuse for a different document. |
| Normalized AST cache upgrades | Advance the internal parser/normalizer cache revision so rc4 entries cannot bypass nested-caption and identifier fixes. A seeded legacy cache reproduces DOCX416 before the change; afterward it rebuilds once, verifies, and subsequent cache hits produce identical bytes. |
| Imported table targets | The semantic index now includes `DataTableBlock` identifiers. A local CSV fixture checks staged resolution, native caption/reference output, and offline verification together. |
| Nested captions and list markers | Captions and attributes are associated inside quotes, callouts, and list items. Table/equation items without an opening paragraph receive a native list marker before their content. The independent verifier checks that marker and the surrounding content in order. |
| Package inspection | Header/footer bookmarks participate in duplicate-name and reference checks. Inspection uses the XML already parsed by validation. |
| Dead-code screening | Ruff checks unused imports and local variables. A reference-name scan across Python source, tests, and scripts found no private function name appearing only at its definition. This screening does not establish reachability for every dynamic hook or public API. |

The latest changes and their user-visible effects are listed in
[CHANGELOG.md](../CHANGELOG.md). The integration branch passed 898 nonvisual tests
before the template-bookmark work, and all 13 CI jobs passed on `eac05ee`. Newer
changes require their own qualification; do not reuse that result as their proof.

The template-bookmark changes passed 912 local nonvisual tests with two optional
visual tests deselected. Ruff, formatting, the existing 11-file mypy gate, and the
diagnostic-catalog check also passed. All 13 hosted CI jobs passed on `bab11c7` in
[run 45880125278](https://github.com/TasinAhmed2508/mddocx/actions/runs/45880125278).

Duplicate names are more than a package-cleanliness issue. Word retains one
bookmark and ignores the others, as documented in
[Microsoft's bookmark implementation notes](https://learn.microsoft.com/en-us/openspecs/office_standards/ms-oe376/88454e96-31cb-4112-b7c2-e6b0f84a2637).

## Local Windows installation check

The workstation had two older installations. Its isolated console tool still ran
1.5.0rc2, and the system Python had 1.3.1 editable metadata pointing at a removed
checkout. The console tool and system Python were both updated from the qualified
public 1.5.0rc4 wheel, with SHA-256
`eeb369373eba00dc435e2e2bbd8ae3a908f3d40358ebf8eca9ccc640690a29e5`.

The following checks passed from CMD and the installed packages, without a source
checkout on `PYTHONPATH`:

- `mddocx --version`, `mddocx-native --version`, and `python -m mddocx --version`
  all report 1.5.0rc4.
- `mddocx shell --no-menu` reaches its interactive prompt and exits cleanly.
- The tool directory is present in the persistent user PATH.
- `mddocx doctor` passes, including the bundled JavaScript runtime, SVG conversion,
  and CSL support.
- The retained ChatGPT sphere-equation fixture converts without diagnostics,
  contains 22 native editable equations, and verifies offline across 43 units.
  The original Downloads files were no longer present at their supplied paths.

These installed-release checks do not qualify the newer integration-branch fixes
as part of the unchanged rc4 release archives.

## Caption numbering qualification

The initial cached-number mismatch is corrected. Earlier captions without identifiers
now advance later caption numbers, and both forward and backward references display
the final values. This applies to figures, tables, listings, imported tables, and charts.
Known recovery placeholders do not consume caption numbers. There are 49 targeted
caption cases. The combined nonvisual suite passed 961 tests, with two optional visual
tests deselected. Ruff, formatting, the 11-file mypy gate, and diagnostic checks passed.

Follow-up Word automation isolated the earlier timeout to save/export operations.
Field updates pass in Word 16.0 for four controlled documents: tables and equations,
each with visible heading numbering enabled and disabled. Word recognizes the two
native equations in each equation document. Captured live Word XML was repackaged
for QA and verifies without findings (nine checked units for each table document,
seven for each equation document). These are live XML captures, not successful Word
SaveAs round trips.

Native Word body drawings were inspected for these cases; each reports one page.
The equation drawings were repeated after matching cell preferred widths to their
table grid. SaveAs2 and PDF export remain unqualified: export also stalled on a plain
one-paragraph baseline. Identified automation processes were stopped, and no user
documents were altered. Inputs, XML captures, and drawings remain outside the checkout
under `D:\Project\.mddocx-active-work\caption-review`.

The combined follow-up passed 979 local nonvisual tests with two optional visual
tests deselected. There are now 58 targeted caption cases, including equation cell
widths, and nine additional normalizer/nested-target cases. Ruff, formatting, the
11-file mypy gate, the diagnostic catalog, and `git diff --check` passed. A separate
Word drawing of nested table/equation list items was inspected and reports one page;
its source and generated DOCX verify across nine units. Empty items, nested-only
lists, and equations followed by explanatory text were also checked independently.

The imported-table follow-up passed all 13 hosted CI jobs on `b98727a`, including
the Windows/Linux/macOS quality matrix, wheel and source-archive smoke checks, and
the optional LibreOffice visual job in
[run 46026661748](https://github.com/TasinAhmed2508/mddocx/actions/runs/46026661748).
After the local-image URI fix, the local suite passed 1,000 nonvisual tests with
two optional visual tests deselected. Ruff, formatting, the 11-file mypy gate,
diagnostic-catalog synchronization, and whitespace checks passed. This newer image
change received final candidate and archive qualification as recorded below.

The first rc5 candidate's Windows/Python 3.13 job exposed a platform difference:
resolving a decoded null character no longer raised the `ValueError` caught on
Python 3.12. It reported a missing image and allowed the project build to continue.
The shared decoder now rejects nulls explicitly before filesystem resolution.
The 77 resource/project/watch checks pass on Python 3.12, and 15 focused image-path
checks pass on Python 3.13. The first candidate qualification was cancelled and
replaced by the final corrected candidate recorded below.

## Published 1.5.0rc5 qualification

The [GitHub prerelease](https://github.com/TasinAhmed2508/mddocx/releases/tag/1.5.0rc5)
is published at commit `4d1033dda7c583b21c4612258ef48bfdaf690936`. All 13 jobs in
[CI run 46030878163](https://github.com/TasinAhmed2508/mddocx/actions/runs/46030878163)
passed, including the Python 3.11–3.13 quality matrix on Windows, Linux, and macOS,
three-platform package smoke checks, and the optional LibreOffice visual job.
The nonvisual suite passed 1,002 tests with two visual cases deselected in that run.

[Release run 46030887281](https://github.com/TasinAhmed2508/mddocx/actions/runs/46030887281)
passed its nine platform qualification jobs, built the wheel and source archive,
and tested both exact archives in clean environments. Checks included matching
module/package versions, both console commands, `python -m mddocx`, `doctor`,
conversion, and offline verification. All 129 packaged source/resource files match
the qualified Git commit after normalizing text line endings. Public downloads
match the qualified SHA-256 hashes:

- Wheel: `57b4d4ca7fac12c2e2a0c82e5d18c41888c01f055a3c3f5918aa96f8801fca58`
- Source archive: `53187460045ea2c7b7c07b30e464cca3e66dafcbf2791da11a83bf1d5174780f`

Five paired local comparisons with rc4 measured 0.6152 to 0.6181 seconds for the
20-section mixed report and 0.8987 to 0.9152 seconds for the 60 by 24 table. Both
workloads produced byte-identical DOCX output across all ten runs. This comparison
does not establish a speedup. It used the same Python 3.12 environment and runner;
peak traced Python memory and engine choices are retained with the samples under
`D:\Project\.mddocx-active-work\release-1.5.0rc5\rc4-rc5-benchmark.json`.

The final 64-second video now links to the GitHub releases page. Eleven timeline
snapshots and the encoded closing frame were inspected. Playback, seeking, looping,
and full MP4 decoding passed, and its compressed narration is unchanged.

## Post-rc5 dependency handling

The review reproduced a batch overwrite: an earlier output could replace an image
referenced by another selected document. Batch preparation now inspects each source
and its effective configuration through the existing file-check service, collecting
known local dependencies before serial or parallel conversion begins. Output checks
reserve the complete set, including paths introduced by document transforms and
encoded local image paths. Preflight failures retain diagnostics without retaining
parsed documents through exception tracebacks. Fail-fast conversion remains serial;
the initial dependency check still examines every selected input.

Single-file watch also missed newly introduced dependencies after a failed build.
The compiler now retains the dependencies discovered during each file attempt,
including failed rendering/publication. Watch records those paths before reporting
the error, so creating a missing CSV triggers another build. Tests cover a missing
file on the first attempt and one introduced after a successful conversion; the
last good output is preserved throughout the failed attempt.

The combined local nonvisual suite passed 1,013 tests with two optional visual tests
deselected. Ruff, formatting, the existing 11-file mypy gate, and the diagnostic
catalog check passed. An additional output-alias regression passes for hardlinks;
the symlink case is skipped on this workstation because symlink creation is not
available. It remains enabled on filesystems that support it. These dependency
fixes are on the integration branch and are not part of the unchanged published
rc5 archives. All 13 hosted jobs passed on `d51497c` in
[run 46036103375](https://github.com/TasinAhmed2508/mddocx/actions/runs/46036103375).

Five alternating paired comparisons with the published rc5 source used 20 reports
per run with the Report theme, headings, a native table, nested lists, and code.
The serial median changed from 2.656 to 2.687 seconds (+1.16%); two-worker conversion
changed from 2.117 to 2.197 seconds (+3.76%). Median peak traced Python memory changed
from 8.05 to 8.15 MiB and from 8.76 to 9.16 MiB, respectively. Each document matched
byte for byte across all ten runs for each worker count. This is a measured cost
of the new dependency protection, not a speedup. The runner and raw samples are
retained under `D:\Project\.mddocx-active-work\batch-dependency-review`.

## Qualification still required after the post-rc5 dependency review

- Optional Word SaveAs/PDF export qualification remains incomplete on this workstation.
- At this review boundary, a confirmed project-cache race remained: a template changed after validation could
  be fingerprinted as the input for output made from the prior snapshot. A later
  build then skips even though the current template is invalid. Isolated reproduction:
  `D:\Project\.mddocx-active-work\project-snapshot-review\reproduce.py` and its JSON
  result (`first_built=true`, `second_skipped=true`). The fix must account for changes
  during acquisition/rendering before certifying output as up to date. This was
  subsequently corrected and qualified on `e473f6f`; see
  [Project input consistency and cache publication](#project-input-consistency-and-cache-publication).
  The earlier single-conversion snapshot test alone did not prove that invariant.
- Continue the review across the remaining paths; the whole-code review is not
  certified complete by the private-name scan.
- Keep Word/LibreOffice layout evidence separate from in-process fidelity results.

The machine-readable construct scope remains
[`feature-matrix.json`](../src/mddocx/feature-matrix.json). Broader 2.x interface and
verification work remains in [FIDELITY_FIRST_V2_PLAN.md](FIDELITY_FIRST_V2_PLAN.md).

## Aggregate diagnostic reports after rc5

Batch conversion and source-check CLI paths now honor both diagnostic-file flags.
The original two-file reproduction creates an empty JSON diagnostic array and a
SARIF report with empty results. Mixed recovery/failure tests check the complete
per-file diagnostic sequence, source locations, native recovery placeholders, and
exit precedence. Fail-fast reports include only attempted inputs; later sources
may still be inspected to protect report destinations.

Report paths are reserved before any batch document is written, against all
selected sources, known resources, planned DOCX names, and other reports. Tests
cover encoded image names, hardlink aliases, templates, bibliography/style files,
and assets referenced by inputs that exceed limits. Declared configuration resources
are retained even when parsing fails. Parsed dependencies survive a later transform
or limit failure. Each report is replaced atomically; a locked destination preserves
the previous report and completed DOCX files, with successful results retained in
the command's JSON response. The Python `report_paths` option only reserves paths;
report serialization remains the caller's responsibility.

The focused reporting suite passed 33 cases on Python 3.13, with two nonapplicable
source-check/output combinations skipped. The follow-up batch dependency suite
passed 12 cases with the unavailable symlink case skipped. Ruff, formatting, the
existing 11-file mypy gate, and diagnostic-catalog synchronization passed. These
changes are integration work, separate from the published rc5 archives.

The combined local nonvisual suite passed 1,047 tests, with three skips (the two
nonapplicable source-check/output combinations and unavailable symlink creation)
and two optional visual tests deselected. The retained log is
`D:\Project\.mddocx-active-work\batch-diagnostic-review\nonvisual.log`.

The earlier SARIF version/distribution correction passed all 13 hosted CI jobs on
`2495d13` in
[run 46037036138](https://github.com/TasinAhmed2508/mddocx/actions/runs/46037036138).
That hosted result does not qualify the newer aggregate-report implementation.

All 13 hosted jobs subsequently passed the aggregate-report implementation on
`c87ad6e` in
[run 46160165537](https://github.com/TasinAhmed2508/mddocx/actions/runs/46160165537).

## Single-file failure diagnostics

The malformed-front-matter reproduction now creates both requested reports with
`PARSE353` and keeps exit 2. Single-file failures retain preceding diagnostics and
their source locations. Tests cover malformed chart declarations, strict math,
invalid encoding, invalid caller configuration, output I/O errors, and unexpected
internal exceptions. A locked report keeps its previous bytes; the original
conversion error remains in the per-file JSON result and the report failure is
reported separately. Known dependency conflicts reject report publication without
replacing an image or previous DOCX.

File checking and compilation now share effective configuration, document transforms,
dependency discovery, and AST-limit enforcement in one preparation method. Dependencies
are retained before a later transform or limit failure. String-only rendering avoids
the file-dependency scan. Reusing a file renderer clears the previous attempt before
source acquisition, so a missing next source does not retain old warnings or paths.

The new human-output test exposed that the warning-only printer hid errors in failed
source checks. The shared printer now displays warnings and errors, with a regression
case for a malformed source checked without `--json`.

The reporting/resilience subset passed 58 tests on Python 3.13, with the two
nonapplicable combinations skipped. Ruff,
formatting, the 11-file mypy gate, and diagnostic-catalog synchronization passed.
These newer changes still require their own hosted qualification and are separate
from the published rc5 archives. If parsing fails before an AST exists, dependency
protection is limited to configured resources and paths already discovered; the
reporting fix does not claim to infer undeclared or unparseable resource references.

A comparison with the batch path reproduced the loss of earlier warnings on both
preparation and rendering failures. Batch results now retain each attempt's
diagnostics, including warnings before a fatal error. The CLI preserves them in
aggregate files and human-readable output, and still adds an error diagnostic for
generic failures after a warning. A fatal build with an earlier recovered block is
not marked as a published recovery. Serial/two-worker tests include a failed input
and a successful neighbor to check that their diagnostics do not leak across files.

The combined local nonvisual suite passed 1,066 tests, with three skips and two
optional visual tests deselected. The complete log is retained at
`D:\Project\.mddocx-active-work\batch-diagnostic-review\complete-failure-nonvisual.log`.

All 13 hosted jobs passed the failure-reporting changes on `79cd11e` in
[run 46161575309](https://github.com/TasinAhmed2508/mddocx/actions/runs/46161575309).

## Theme and layout source review

This pass inspected these 20 first-party Python files and their connected callers:

| Area | Files |
| --- | --- |
| AST traversal and table planning | `ast/base.py`, `layout.py`, `layout_table.py`, `table_grid.py`, `render/tables.py` |
| Theme/style definitions | `styles/__init__.py`, `styles/default.py`, `styles/fonts.py`, `styles/themes.py` |
| Document flow and text policy | `render/renderer.py`, `render/document_setup.py`, `render/sections.py`, `render/headers_footers.py`, `render/front_matter.py`, `render/text_blocks.py` |
| Math and reference surfaces | `render/context.py`, `render/math_renderer.py`, `render/math_blocks.py`, `render/citations.py` |
| Run/font XML | `ooxml/text.py` |

The style review reproduced partial application of `preserve_template_styles=False`.
Existing captions, title-page styles, notes, and callouts retained old formatting,
while refreshed body styles could retain an old color. Canonical styles now share
one preservation/refresh decision. Disabling preservation removes their previous
paragraph/run properties before applying current theme settings. The default
preservation path leaves existing definitions intact, and explicit mapped company
style targets retain their formatting. Six themes are covered in both modes.

Generated titles, abstract headings, and bibliography headings also forced the
body font onto text runs, overriding their heading style. They now inherit the
style's Latin font while retaining script-slot and direction handling. A seeded
v25 project-cache entry reproduces the old title font; the v26 engine rebuilds it
once with the corrected appearance, then reuses the current result.

Layout planning now uses `ast.base.iter_nodes`, removing its duplicate walker.
A focused case checks nested content, note content, and metadata exclusion.
The new style tests retain the verifier's explicit `VERIFY304` coverage limitation
for templates while independently checking the generated style formatting and
native table content.

The controlled before/after DOCX files passed package inspection and opened in
Word as one page with one native equation each. Their native Word range drawings
were inspected: the updated report applies the intended title font, caption size,
and callout formatting; merged table headers and Bangla/English text remain readable.
The Bangla run uses SutonnyMJ with Bijoy text at the output boundary. Inputs, DOCX
files, drawings, and scripts are retained outside the checkout under
`D:\Project\.mddocx-active-work\theme-review`. This is range-drawing evidence;
Word SaveAs/PDF export remains separately unqualified.

All 16 style-policy cases passed locally, and 17 style/cache cases passed on Python
3.13. Ruff, formatting, the existing 11-file mypy gate, and diagnostic-catalog
synchronization passed. Further source areas remain under review.

The combined local nonvisual suite, including the expanded six-theme matrix,
passed 1,084 tests with three skips and two optional visual tests deselected. The
log is retained at
`D:\Project\.mddocx-active-work\theme-review\nonvisual-all-themes.log`.

All 13 hosted jobs subsequently passed the theme/layout changes on `d1a98a1` in
[run 46163363764](https://github.com/TasinAhmed2508/mddocx/actions/runs/46163363764).

## Rich links and template font inheritance

The two text-policy defects previously listed above are corrected. Internal and
external links now use the shared inline renderer, retaining inner and surrounding
emphasis, code fonts, breaks, pictures, native equations, and tooltips. The Word
hyperlink container supports native math as documented by the
[Open XML SDK](https://learn.microsoft.com/en-us/dotnet/api/documentformat.openxml.wordprocessing.hyperlink?view=openxml-3.0.1).
The independent verifier now derives linked expected content recursively; deleting
a linked OMML object produces `VERIFY303` rather than passing as flattened text.

Preserved or mapped template styles now supply inherited fonts and emphasis to
plain text runs. Explicit body/code/script fonts and custom fallback lists remain
effective. Newly created table text can inherit a mapped body style. An existing
preserved table style retains its own ancestry. Fenced code inherits its template
code font; inline code retains a monospace font. The v27 project engine rebuilds
v26 output-cache entries once instead of retaining the old directly applied font.

Single-row data tables containing native math now participate in accessibility
header checks. Numbered-equation layout tables are identified by the second cell's
`SEQ Equation` field, so a math fallback does not turn layout scaffolding into a
reported semantic table.

This pass also inspected `ast/inline.py`, `render/lists.py`, `render/figures.py`,
`render/code_blocks.py`, `ooxml/notes.py`, and `accessibility.py` in full, together
with connected inline verification, field emission, and project-cache paths.
The focused link/style suite passed 43 cases, including four accessibility cases.
The style matrix covers canonical and mapped styles, preservation modes, explicit
font overrides, Chinese/Arabic slots, notes, tables, and code. A seeded v26 project
cache checks rebuild and subsequent reuse. The complete nonvisual suite passed
1,112 tests with three skips and two optional visual tests deselected. The retained
log is `D:\Project\.mddocx-active-work\inline-fidelity-review\nonvisual-complete.log`.
The Python 3.13 link/style/cache subset passed 45 cases. Ruff, formatting, the
existing 11-file mypy gate, diagnostic-catalog synchronization, and whitespace
checks passed. All 13 hosted jobs passed this change on `dc926fd` in
[run 46166451699](https://github.com/TasinAhmed2508/mddocx/actions/runs/46166451699),
including archive smoke checks and the optional LibreOffice visual job.

Owned before/after fixtures passed package validation and opened read-only in Word.
The published rc5 baseline flattened linked equations (zero native objects in the
body or notes) and used Aptos for the mapped Georgia body style. Current output
contains two body equations and one footnote equation, and Word resolves the body
font to Georgia. Both report one page. The complete updated native Word range
drawing was inspected for linked formatting, equations, Bangla/English text, table
content, code, and the footnote. Inputs and evidence remain outside the checkout at
`D:\Project\.mddocx-active-work\inline-fidelity-review`. This does not qualify Word
SaveAs/PDF export or the remaining source review. These changes are separate from
the published rc5 archives.

The subsequent acquisition/parser pass read `data.py`, `render/data_tables.py`,
`resources/{__init__,models,network,paths,media,preparation,resolver}.py`,
`parser/{frontmatter,compatibility}.py`, `attributes.py`, `limits.py`, `source.py`,
`cache.py`, `output.py`, and `reproducibility.py`. It confirmed a separate
allocation defect: a two-line code fence with `highlight="1-100000"` stores 100,000
line numbers before rendering. The bounded reproduction peaked at 9,047,061 traced
Python bytes in the current environment.

### Bounded code highlighting and cached field types

Highlight range expansion now stops at the actual code-line count, including
reversed ranges and individual line references beyond the block. The same fresh
process probe stores two line numbers and peaks at 68,892 traced Python bytes.
These measurements concern this controlled allocation defect, not general document
throughput. Fourteen source-to-DOCX cases cover both attribute aliases, huge and
reversed ranges, selected line shading, preserved code text, and offline verification.
The existing helper behavior remains available when no block bound is supplied.

Five paired fresh-process probes isolated that range expansion by disabling the
new bound for the legacy comparison. Median parse time was 0.07684 seconds versus
0.00828 seconds, and median traced Python peak memory was 9,047,148 versus 68,916
bytes. This is a controlled oversized-highlight workload, not a whole-release or
ordinary-report speedup. The runner, source hash, Python version, and all samples
are retained at `D:\Project\.mddocx-active-work\inline-fidelity-review\probe-highlight-allocation.py`
and its adjacent JSON report.

The cache test also reproduced tuple-valued AST fields becoming lists after JSON
round trips. Decoding now restores fields with tuple defaults, retaining ordinary
list fields. Code highlighting, chart series/secondary-series names, and imported
table columns round-trip with dataclass equality. The parser13 cache namespace
rebuilds older entries once; subsequent cache hits produce identical DOCX bytes.
The focused compiler/cache suite passed 38 cases on Python 3.12 and Python 3.13.
The combined nonvisual suite passed 1,129 tests with three skips and two optional
visual tests deselected. Ruff, formatting, the 11-file mypy gate, diagnostic-catalog
synchronization, and whitespace checks passed. The complete log is retained at
`D:\Project\.mddocx-active-work\inline-fidelity-review\nonvisual-bounded-highlighting.log`.
All 13 hosted jobs subsequently passed the bounded-highlighting/cache changes on
`1dbf752` in [run 46166987860](https://github.com/TasinAhmed2508/mddocx/actions/runs/46166987860).

The source review additionally covered `ast/{block,codec}.py`,
`math/{__init__,models,macros,normalize,converter,preflight,sidecar}.py`,
`interactive/{__init__,workspace,opening,tokenize,history,fonts}.py`,
`parser/__init__.py`, and `normalize/semantic.py`. The workspace inventory uses
`iterdir` and checks the resolved parent, preserving the requested current-folder
scope. This is review coverage, not a claim that all remaining code is qualified.

The connected review also read `dependencies.py`, `linkcheck.py`, `recovery.py`,
`profiling.py`, `render/charts.py`, `chart_data.py`, `watch.py`, and `completions.py`.

### Malformed link destinations

The review reproduced `ValueError: Invalid IPv6 URL` for `https://[bad` in offline
mode without making a network request. The checker now validates URL structure,
ports, whitespace, and control characters before either offline handling or network
access. Transport URL rejections become malformed-link results too. One bad URL
therefore does not abort neighboring checks. Cached results retain the same status.

Eighteen added cases exercise online/offline handling with a stubbed transport,
malformed IPv6 brackets and ports, whitespace/control characters, transport errors,
deduplication, order, and CLI JSON. Normal CLI mode returns 0 with the complete report;
strict mode returns 3 for malformed links. The 27-case academic/reference suite
passed on Python 3.13. The combined nonvisual suite passed 1,147 tests, with three
skips and two optional visual tests deselected. Ruff, formatting, the 11-file mypy
gate, diagnostic-catalog synchronization, and whitespace checks passed. The retained
log is `D:\Project\.mddocx-active-work\inline-fidelity-review\nonvisual-link-validation.log`.
All 13 hosted jobs passed the malformed-link changes on `9c5ef70` in
[run 46167456842](https://github.com/TasinAhmed2508/mddocx/actions/runs/46167456842).

The review also read `api_stability.py`, `schema_order.py`,
`template_inspection.py`, and `diagnostics/reporter.py`. Remaining template review
included section geometry and templates that omit explicit page settings, addressed below.

## Template page geometry and section configuration

Inspection previously raised `AttributeError` when `pgSz` or `pgMar` was absent.
Rendering a table raised `TypeError` when comparing missing dimensions; images
and note widths also depend on those properties. Plain text could succeed and
hide the defect. A second reproduction showed that page/header/footer overrides
only configured the first existing template section while new content was appended
to the last section.

`ooxml/sections.py` now provides one missing-value policy for rendering and inspection:
Letter dimensions, one-inch margins, half-inch header/footer distances, and no gutter.
Explicit values, including zero margins and partial page sizes, are retained.
Document setup configures every existing section. Inspection validates the package
first, and the CLI handles the resulting `MddocxError` as exit 2. A seeded v27
project cache rebuilds once under the v28 engine and then reuses its result.

Owned fixtures were opened read-only in Word before and after the change. The source
fixtures cover absent geometry, a previous custom-sized section, an orientation flag
without dimensions, a partial size, and partial margins. Word resolved absent dimensions
to 612 by 792 points and absent margins to 72 points rather than inheriting the previous
custom section's dimensions. Six original section records match all measured geometry
values in the corrected outputs. The mixed report opens with 612 by 792, 792 by 612,
then 612 by 792 point sections, retaining portrait/landscape/portrait transitions.
These are direct Word geometry observations; they do not qualify SaveAs/PDF export.
Fixtures, generation scripts, original/updated geometry JSON, and test logs remain at
`D:\Project\.mddocx-active-work\template-geometry-review` outside the workspace root.

The 16 focused geometry cases pass, including native tables and math, body/note images,
automatic rotation and restoration, explicit page overrides, retained template content,
preserved or overridden headers/footers, invalid packages, source-file preservation,
and cache rebuilding. The combined template/style/bookmark subset passed 60 cases on
Python 3.13. The earlier connected renderer subset passed 130 cases before the final
six geometry cases were added. Ruff, formatting, the 11-file mypy gate, and diagnostic
catalog checks pass. The combined nonvisual suite passed 1,163 tests, with three
skips and two optional visual cases deselected; the complete log is `nonvisual.log`
in the geometry review directory above. All 13 hosted jobs passed on `5212b20` in
[run 46281726654](https://github.com/TasinAhmed2508/mddocx/actions/runs/46281726654).
Word's checked executable version is 16.0.20625.20108.

The adjacent template-format review confirmed the remaining DOTX mismatch using
`actual-template.dotx` in the same directory: CLI help advertises DOCX/DOTX, but
compilation reported `CONFIG302` before loading the valid template package. The
following change closes that mismatch.

## Shared template loader and DOTX support

Rendering and inspection now share `templates.load_template`. It validates the
input package once and opens those exact bytes. For a DOTX main part, it changes
only the in-memory content type to the regular document type before `python-docx`
loads it. No global part-factory registrations change, and the template file stays
intact. Macro checks and package budgets apply even if output validation is disabled.
Unknown main-part types are rejected instead of being rewritten indiscriminately.
Package diagnostics carry the template's source path.

Fifteen new cases cover DOCX/DOTX and uppercase extensions, output validation on/off,
mapped fonts, header pictures, footers, native tables/math, body pictures, bookmark
reservation, inspection/CLI parity, macro policy, package budgets, overwrite rejection,
serial/parallel byte equality, and project-cache dependency/failure handling. The
template-snapshot case replaces the source file after validation and checks that
rendering retains the already validated template. The v29 project engine invalidates
older output-cache entries that could bypass the new input-validation policy.

The template/style/bookmark/release subset passed 87 cases before the snapshot case
was added. All 31 DOTX/geometry cases passed on Python 3.13. The controlled DOTX
fixture opened read-only in Word as template type 1/save format 14; its generated
DOCX opened as document type 0/save format 12. Both report one page. Word recognizes
the output's native equation, table, body picture, and retained header picture. The
mapped body font resolves to Georgia. The native Word range drawing was inspected
for the heading, Bangla/English text, table, native fraction, and body picture.
Fixtures, output, Word metadata, and the inspected drawing remain outside the root
at `D:\Project\.mddocx-active-work\dotx-review`. SaveAs/PDF export remains separate.
The combined nonvisual suite passed 1,178 tests with three skips and two optional
visual tests deselected. Ruff, formatting, the existing 11-file mypy gate,
diagnostic-catalog synchronization, and whitespace checks passed. The retained log
is `D:\Project\.mddocx-active-work\template-geometry-review\nonvisual-dotx.log`.
`scripts/smoke_install.py` now exercises a real DOTX from installed wheel/source
archives, including its output type and retained header. Clean-archive and hosted
qualification use separate evidence. Both exact private archives built from
`b6d294a` passed metadata checks and separate fresh Windows Python 3.12 installs.
Their installed smoke test passed chemistry, SVG, CSL, HTML tables, DOTX conversion,
and verification, and both console commands report the matching package version.
`templates.py` imports from the new environments' `site-packages` with `PYTHONPATH`
removed. Hashes and qualification details are retained outside the root under
`D:\Project\.mddocx-active-work\dotx-artifact-smoke\QUALIFICATION.md`.
These private development-version archives must not replace the published rc5
assets. All 13 hosted jobs subsequently passed on `4914629` in
[run 46283296673](https://github.com/TasinAhmed2508/mddocx/actions/runs/46283296673).

## Project input consistency and cache publication

An owned DOTX reproduction confirmed that the earlier builder could consume the
validated original template but hash a replacement file afterward. The next build
incorrectly skipped with that invalid replacement still present. The original
`reproduction.json` remains under
`D:\Project\.mddocx-active-work\project-snapshot-review`.

Project readers now record consumed local input versions within a context variable.
Before writing the DOCX, the builder rechecks those versions and rejects changes or
mixed repeated reads with source-located `PROJECT830`. Local image snapshots retain
their original picture names and bytes; bounded chunk reads avoid allocating the
whole resource budget for a small picture. CSV remains streamed. The project output
cache includes the effective caller-supplied manifest values, missing dependencies,
and diagnostics; malformed diagnostic records rebuild. Existing dependencies that
were not consumed disable cache publication. The v30 engine rebuilds older states.

Project watch retries `PROJECT830` even when a file's size and timestamp were restored.
A failed cache write after DOCX publication reports warning `CACHE403`, preserving
the valid output and previous cache. The shared configuration-dependency collector
replaces the older project-only implementation that discarded missing resources.
Rendered dependencies also join output-collision protection. Recursive custom YAML
metadata reaches the existing `LIMIT403` boundary rather than crashing in fingerprint
serialization; the previous output and cache remain unchanged.

There are 23 focused regression cases. They cover source/include/template/data/CSL/
bibliography/image/manifest changes, mixed repeated includes, programmatic manifest
settings, missing resources becoming available, cached warnings, corrupt diagnostics,
output hashing races, cache permissions, automatic watch retry, independent concurrent
projects, legacy states, picture-name/content preservation, bounded snapshot memory,
and recursive metadata failure safety. All 23 pass on Python 3.12 and 3.13. The earlier
combined 56-case Python 3.13 project/template subset also passed. The combined local
nonvisual suite passed 1,200 tests, with three skips and two optional visual tests
deselected, before the final metadata fingerprint guard was added; that guard has
the focused checks above. Ruff, formatting, the diagnostic catalog, the existing
11-file mypy gate, the new input-version helper's type check, and whitespace checks
pass. All 13 hosted jobs passed the exact committed change on `e473f6f` in
[run 46286292644](https://github.com/TasinAhmed2508/mddocx/actions/runs/46286292644),
including the final metadata safeguard, the nine platform/Python quality jobs,
and clean wheel/source installation checks.

The owned reproduction now reports `PROJECT830`, byte-for-byte preservation of the
previous DOCX/cache, and correct reuse after restoring the original template; see
`fix-verification.json` beside the original report. Five paired benchmark samples
retain identical document bytes and measure the correctness overhead and traced
Python memory in [PERFORMANCE.md](PERFORMANCE.md#project-input-consistency-checks).
Remote-resource freshness remains governed by the resolver's separate cache policy.

## Math script fidelity and shared native limit emission

The read-through now includes the remaining basic LaTeX parser and MathML-to-OMML
renderer. Direct comparisons with the bundled MathJax runtime show that the basic
parser treated an unbraced numeric script such as `x^12` as `x^{12}`, while MathJax
places only `1` in the script. Duplicate scripts such as `x_i_j` are more serious:
the primary engines reject them, but the earlier basic fallback silently replaced
`i` with `j` and returned editable output. The original comparisons remain as
`math-followup.json` in the project review staging directory.

Scripts now share the required-argument reader, consuming one unbraced token while
preserving explicit groups. Decimal-point tokens follow that same rule. Duplicate
subscripts and superscripts raise a conversion error before replacing content.
Existing warning mode retains the complete equation as editable source text with
source-located `MATH201`; strict math mode fails while retaining the previous DOCX.
Valid grouped nested scripts remain native. The v31 project engine invalidates
older outputs, and a seeded v30 state proves that a cached truncated equation
rebuilds with the corrected source-preserving behavior and retained warnings.

The duplicate script-argument reader and `_append_limit` emitter were removed.
Limit scripts use the shared generic native emitter, with focused expectations for
lower, upper, and combined limits, child order, and text. Twenty-one focused cases
cover these paths and end-to-end publication. The connected math suite passed 605
cases on Python 3.12; the math/project subset passed 628 on Python 3.13. An owned
document rendered strictly through the basic engine verifies through the normal
converter across nine units with no findings; its source, DOCX, and verification
JSON are retained as `script-fidelity.*` in the review staging directory.

The old 250-case conformance test disabled `latex2mathml` but could still select the
sidecar, so its previous description did not prove basic-engine coverage. It now
runs all 250 cases through each engine independently and asserts the selected
engine. A missing optional MathJax runtime skips that engine's cases explicitly;
the basic engine's 250 cases still run. No unrestricted TeX or layout claim follows
from these structural checks.

The combined nonvisual suite passed 1,472 tests, with three skips and two optional
visual cases deselected, in 228.96 seconds. The retained log is `nonvisual-math.log`
in the same staging directory. Ruff, formatting, the existing 11-file mypy gate,
diagnostic-catalog synchronization, and whitespace checks pass. Hosted CI and the
next release's exact artifacts require their own qualification.
All 13 hosted jobs subsequently passed the math change on `8a045a4` in
[run 46287015589](https://github.com/TasinAhmed2508/mddocx/actions/runs/46287015589).

## Project-watch source discovery and baseline retention

An owned manifest using `chapters/*.md` misses a new matching chapter created while
the initial watch build renders. The build succeeds from its original source list,
then the watch loop replaces its baseline with a post-build snapshot that already
contains the new file. Three subsequent polls emit no change event; the new chapter
is absent from the DOCX. `watch-followup.py` and `watch-followup.json` retain the
fixture path, events, and actual output text outside the checkout. The `PROJECT830`
retry checks cover consumed inputs; newly matching files need watch discovery.

Project watch now retains its pre-build baseline across initial and later builds.
Changes made during rendering or by a build-event callback remain visible at the
next poll. Path-based startup builds refresh the manifest after taking that baseline;
explicit caller-supplied manifest objects retain their values. Generated output paths
stay ignored across manifest output renames, including a rename during startup.
This prevents the old output from causing a spurious extra rebuild when a new output
name is selected. Failed saves retain the previous DOCX and a later valid save builds.

Nine focused cases cover initial/later glob discovery, startup discovery, caller
manifest values, build-callback edits, startup output changes, stable watch polling,
output renames, and recovery after invalid front matter. The combined project subset
passed 51 cases on Python 3.13. The owned reproduction now emits exactly `build`,
`change`, `build`, includes both chapters in the DOCX, and stays idle during the next
poll; see `verify_watch_fix.py` and `watch-fix-verification.json` in the staging
directory. The full nonvisual suite qualifies the connected code separately.

The combined nonvisual suite passed 1,481 tests, with three skips and two optional
visual cases deselected. The retained log is `nonvisual-watch.log` in that directory.
Ruff, formatting, the existing 11-file mypy gate, diagnostic-catalog synchronization,
and whitespace checks pass. Hosted checks qualify the exact committed revision
separately. The adjacent read-through also confirmed that `interactive/workspace.py`
uses `iterdir` and excludes resolved paths outside the current directory, retaining
the requested nonrecursive shell discovery behavior. All 13 hosted jobs passed
the project-watch change on `75b1b29` in
[run 46287768778](https://github.com/TasinAhmed2508/mddocx/actions/runs/46287768778).

## Single-file-watch consumed input versions

The read-through of `watch.py` and `test_author_workflow.py` confirmed a related
discovery problem. If a newly discovered image changes after the first conversion
but before dependency tracking records its metadata, watch records the replacement
as its baseline and never rebuilds. The owned reproduction publishes the original
blue image, changes the source image to red before tracking, then polls three times
without another build. `file-watch-followup.py` and `file-watch-followup.json` retain
the fixture path, events, current image hash, and actual embedded image comparison.

Single-file watch now captures local input versions within each conversion and
compares the consumed versions with disk before establishing its next polling
baseline. A changed input stays pending until the existing stable-sample debounce
triggers a rebuild. This also handles already known inputs and timestamp-preserving
changes, without forcing another conversion for unchanged dependencies. Image
snapshots use the previously qualified bounded reader and preserve picture names.
Input tracking ends before callbacks run and resets on success or failure.

Twelve focused cases cover Markdown, PNG, BOM/CRLF CSV, and bibliography changes
after the initial and subsequent conversion, stable dependency polling, an unreadable
post-build recheck, watch-once success/failure, and context cleanup. The unchanged
image output matches a direct conversion byte for byte. All 34 connected watch/
author-workflow cases pass on Python 3.12 and 3.13. The owned image reproduction
now produces two builds, embeds the current red image, and stays idle afterward;
see `verify_file_watch_fix.py` and `file-watch-fix-verification.json` beside the
original reproduction. The full suite qualifies the connected code separately.

The CLI caller review found that project watch passed an already loaded manifest
object, bypassing the path-based startup refresh. It now passes the manifest path;
two end-to-end watch-once cases cover default output and a project-relative output
override while a chapter is introduced during startup. Caller-supplied Python
manifest objects retain the behavior qualified above.

The combined nonvisual suite passed 1,493 cases, with three skips and two optional
visual cases deselected, before that final one-line CLI caller correction and its
two new cases. The final connected 34-case checks above cover the correction.
The retained full log is `nonvisual-file-watch.log` in the staging directory.
Ruff, formatting, the existing 11-file mypy gate, diagnostic-catalog synchronization,
and whitespace checks pass. Hosted CI qualifies the exact committed revision and
the next release's archives require their own installation checks.
All 13 hosted jobs subsequently passed the final watcher/CLI change on `b249481`
in [run 46288471468](https://github.com/TasinAhmed2508/mddocx/actions/runs/46288471468).

The adjacent source review also read `interactive/history.py`, `fonts.py`,
`opening.py`, `tokenize.py`, and `__init__.py`, alongside the workspace discovery
module above. That read-through does not establish reachability of every shell
command or qualify all concurrent shell-state writes.

## Interactive shell diagnostics and persistent state

The full read-through of the seven `interactive` modules found several concrete
gaps. `check` discarded a real returned `MATH101` and printed only `OK`; build/watch
also omitted returned build warnings. Shell watch passed a preloaded manifest,
bypassing startup source refresh. The recent-history loader accepted empty records,
and the shell treated an existing directory as its last document. Project config
parsing could expose uncaught YAML/type errors or replace a false/zero YAML root
with an empty mapping. Config changes wrote directly to the user's manifest.

History and preferences each reused a fixed `.tmp` name. An owned pending-file
probe confirmed that saving preferences overwrote and removed another pending
write. Both now reuse `output.atomic_write_bytes`, as does project configuration
editing. Unique sibling files isolate pending writes and failed replacement leaves
the previous state/manifest intact, with owned temporary-file cleanup. Concurrent
preference writers publish complete independent JSON snapshots. Recent history
remains best-effort; atomic publication does not merge concurrent list updates.

A shared shell reporter stores returned diagnostics directly and displays warnings
without a JSON serialize/parse round trip. Source checks clear stale warnings on a
later clean check. Build/watch expose cache-publication warnings while retaining
the valid DOCX. Shell watch uses path-based startup refresh. Invalid recent paths,
directories, and unavailable output files are skipped. A shared config YAML reader
reports source-located `PROJECT810`/`PROJECT811`; invalid render mappings report
`PROJECT821`. Invalid edits preserve the original bytes. A redundant identity
command alias was removed; supported command names stay available.

Twenty focused cases cover pending-file isolation, concurrent preferences, failed
state/manifest replacement, Unicode config edits, malformed history/configuration,
unavailable recent outputs, warning retention and clearing, cache failure warnings,
shell-watch startup discovery, and rendering with unavailable recent history. The
connected 47-case shell/author-workflow/project-watch subset passes on Python 3.13.
Ruff, formatting, the existing 11-file mypy gate, diagnostic-catalog synchronization,
and whitespace checks pass. The full nonvisual run and exact-commit hosted checks
qualify the connected implementation separately.
The combined local nonvisual suite passed 1,515 tests, with three skips and two
optional visual cases deselected, in 176.43 seconds. The retained log is
`D:\Project\.mddocx-active-work\project-snapshot-review\nonvisual-shell.log`.

## 1.5.0rc6 candidate boundary

The candidate advances package/import metadata to `1.5.0rc6`; the active checkout
is now `D:\Project\mddocx\mddocx-1.5.0rc6`, matching the workspace convention. Both
isolated development environments were refreshed at the new path. The release/
installation compatibility subset passed 52 cases, and both console commands plus
`python -m mddocx` report `1.5.0rc6`. The v1 API fixture remains in the test matrix.
The preceding full local suite and per-change measurements are recorded above.

The release build runs through `workflow_dispatch` on the candidate commit, which
qualifies its exact wheel/source archives without executing the tag-only PyPI job.
Publication to GitHub uses the non-`v` tag `1.5.0rc6` only after those archives pass
qualification. Exact hashes and clean-install evidence belong with the final
GitHub release; this preparation note is not evidence that publication has happened.
The broader source review and v2 interface work remain active.

## Verified 1.5.0rc6 GitHub publication

The [GitHub prerelease](https://github.com/TasinAhmed2508/mddocx/releases/tag/1.5.0rc6)
was published from annotated tag `1.5.0rc6`, which resolves remotely to
`3a9e875a6de5b2686fdd628d82c9634bf1897660`. The exact candidate passed all 13
[CI jobs](https://github.com/TasinAhmed2508/mddocx/actions/runs/46290088597).
All nine matrix checks and the build job passed in the
[release workflow](https://github.com/TasinAhmed2508/mddocx/actions/runs/46290089249).
That workflow ran by manual dispatch; its PyPI publication job was skipped.

The exact wheel and source archive passed clean installation, doctor, command/
metadata parity, conversion, and verification on Linux. Both were downloaded from
that workflow and installed separately on Windows CPython 3.12.10. Each Windows
environment imported mddocx and located its Node runtime inside its own environment,
passed the installed smoke check, and then passed 735 fidelity/compatibility cases
using the frozen candidate's test fixtures. `pip check` passed in both environments.

The published archive hashes are:

- Wheel, 421,337 bytes: `2eb42dd3ede6398ef5c58f257a5ef5bb2923c7f5636cfd2cb1a985c4ff43d9de`.
- Source archive, 496,425 bytes: `9490183343b4ef4e24d026cde3dc4bf3bc0a5e65db644842cf5b2f2c91974164`.

All four public assets were downloaded after publication and match their qualified
local bytes and GitHub asset digests. An anonymous download of the public wheel
also matched the expected SHA-256. The release attaches `QUALIFICATION.md` and
`SHA256SUMS.txt`. Scripts, logs, fixture snapshot, dependency inventories, and the
publication verification JSON are retained outside the root at
`D:\Project\.mddocx-active-work\release-1.5.0rc6-3a9e875`.

An independent source-to-DOCX check of all seven reference cases fully matches the
multilingual, wide-table, math, and list cases. The technical report, Mermaid, and
template cases report the documented incomplete scopes for citations/generated
front matter, Mermaid panels, and template content. The first two can also list
generated content as differences. These three are not clean verification matches;
all seven separately pass their structural golden expectations. The public
qualification report records that distinction. Broader source review and completion
of those verification scopes remain required work; publication does not complete
the overall improvement goal.

## Source-ordered citations and independent bibliography verification

The bibliography/CSL/reference read-through reproduced an ordering defect: placing
the bibliography before `[@b]` and then `[@a]` emitted entries in database order
(`Alpha` as 1, `Beta` as 2), while the later citations numbered `b` as 1 and `a` as 2.
An early bibliography could also include unrelated works or omit later cited ones.
Punctuation and truncated citation keys could reuse a bookmark, as could a source
heading or template bookmark named `cite_a`. Known citations without any requested
bibliography emitted dangling internal links and failed package validation.

The renderer now prepares citation order from the normalized source before emitting
body content, inserting note citations at the first source reference to each used
note. Bibliography position does not determine selection or numbering. The shared
reference registry reserves distinct citation bookmarks, including source/template
reservations, and caches suffix counters. Number maps remove repeated list scans.
Without a bibliography, citations remain editable text. A prior heading is reused
only when it is the immediately preceding body paragraph. Project engine version
v32 rebuilds older cached output once. Public convenience entry points are retained.

The offline verifier derives expected citations and bibliography formatting from
the normalized source and effective settings; it reads actual text, links, and
paired bookmark ranges independently from the DOCX. It checks selection, order,
suffixes, numeric labels, DOI/URL targets, and entry bookmark placement. The CLI
shares bibliography/CSL argument definitions with conversion. Missing keys and an
unavailable requested CSL style report incomplete coverage; bibliography warnings
survive `Compiler.verify` and JSON serialization. Verification does not call the
renderer or access the network, asserted by tests that disable those operations.

Focused cases include bibliography placement, used/unused notes, colliding keys and
source/template names, suffix allocation, inclusion settings, front matter, local
CSL, missing styles, CLI parity, and legacy project-cache rebuilding. Independently
edited DOCX packages detect changed citation text/targets, bibliography text,
missing entries/bookmarks, collapsed/swapped bookmark ranges, and changed DOI links.
Dangling links remain invalid input (`DOCX414`); valid packages with unlinked
entry/bookmark deletions report verification drift. Generated front matter, Mermaid
panels, and full template verification remain incomplete scopes.

The implementation passed 1,557 nonvisual tests (three skips, two visual cases
deselected) in 183.12 seconds; the retained log is
`D:\Project\.mddocx-active-work\project-snapshot-review\nonvisual-citations.log`.
The final connected Python 3.13 subset passed 97 cases, including three additional
test-only checks added after full-suite collection. Ruff, formatting, the existing
11-file mypy gate, diagnostic-catalog synchronization, and whitespace checks pass.
The seven-case structural differential corpus matches frozen published rc6.
Five paired benchmark runs preserve all measured output bytes; the direct numeric
database workload improves by 96.0%, while mixed-report conversion is effectively
unchanged. See [the measurements and memory tradeoff](PERFORMANCE.md#citation-lookup-and-bibliography-ordering).
These changes belong to the Unreleased section; published rc6 archives are unchanged.
All 13 hosted jobs passed citation commit `3333222` in
[run 46385566037](https://github.com/TasinAhmed2508/mddocx/actions/runs/46385566037),
including the nine Python/platform combinations, three package checks, and optional
Linux visual check. The job snapshot is retained as `citation-review/ci-3333222.json`
under the external staging directory.

## Bibliography input validation follow-up

Owned CSL-JSON probes reproduced raw `AttributeError` failures for a single entry,
a non-object entry, a string author, and a null issued date. The same read-through
found that integer ID zero was discarded, empty author objects could lead to an
`IndexError`, and literal organization authors were lost. The original results are
retained in `D:\Project\.mddocx-active-work\citation-review\input-probes.json`.

The shared loader now accepts single entries, arrays, and legacy entry mappings,
and validates IDs and name/date containers. It rejects duplicate IDs instead of
silently replacing an entry. Malformed JSON syntax and shape errors report fatal
`CITE202` with the bibliography path, available syntax-error line, and remediation.
Optional null/missing names and dates behave as unspecified values. ID zero is
preserved. Literal organization authors retain their full names in citation text,
bibliography text, and data passed to a local CSL formatter. Ordinary person names
keep their existing formatting. The link-check command catches these diagnostics
and honors JSON output for input failures. Project engine v33 prevents older cached
output from bypassing the new validation.

Tests exercise valid entry shapes, corporate authors through a real local CSL
conversion and independent verification, optional fields, malformed roots/entries/
names/dates, duplicate IDs, JSON syntax locations, and previous-output preservation
with recovery both disabled and enabled. Python, conversion CLI, verification CLI,
offline link-check, batch diagnostics, and old project-cache behavior are covered.
Qualification of this follow-up is recorded separately below; the preceding hosted
run covers the citation commit, not these subsequent loader changes.

The final follow-up implementation passed 1,586 nonvisual tests, with three skips
and two optional visual tests deselected, in 185.74 seconds. The full log is
`D:\Project\.mddocx-active-work\citation-review\nonvisual-input-validation.log`.
The connected 98-case citation/bibliography subset passes on Python 3.12 and 3.13.
Ruff, formatting, the 11-file mypy gate, diagnostic-catalog synchronization, and
whitespace checks pass; the seven-case structural differential corpus still
matches published rc6. The independent source-to-DOCX corpus check retains four
full matches; the technical report's remaining findings are now confined to its
generated TOC, with Mermaid panels and full template content still incomplete.
The detailed report is `citation-review/reference-corpus-verification.json` under
external staging. Hosted CI for the follow-up qualifies its exact committed source
separately; these changes remain unreleased.
All 13 jobs subsequently passed bibliography-input commit `6ea4b46` in
[run 46387082455](https://github.com/TasinAhmed2508/mddocx/actions/runs/46387082455).
The hosted job snapshot is retained as `citation-review/ci-6ea4b46.json` under
external staging. This run precedes the Bangla property-order correction below.

## Bangla fonts on styled runs and citation links

A real mixed-script citation probe then reproduced `DOCX422` in the final Bangla
font pass: a run inherited its font, but already had hyperlink color/underline
properties. The pass appended a newly created `w:rFonts` after `w:u`, violating
Word's run-property sequence. The same failure applied to styled template/header/
footer runs without a direct font. This is a package-order failure, not evidence
of a problem in the font's glyph metrics.

The package-boundary pass now uses the existing ordered `get_or_add` helper when
adding font properties. Unicode remains in the source/AST. SutonnyMJ encoding and
font selection stay confined to Bangla output runs; English and punctuation retain
their normal font behavior. Bold, italic, underline, and internal hyperlink targets
are preserved. Project engine v34 invalidates older output caches once.

Five focused cases cover styled body/header/footer runs and internal links with
SutonnyMJ and Nirmala UI, and real Bangla organization citations with legacy,
Unicode, or disabled font overrides. The real citation DOCX verifies independently
across three units. The connected 53-case Bangla/citation subset passes on Python
3.12 and 3.13. The owned reproduction and successful run/font/verification report
are retained as `citation-review/probe_citation_fonts.py` and
`linked-citation-font-probe.json` under external staging. The full suite and exact
commit's hosted checks qualify the connected implementation separately. These are
structural/font-encoding checks; no new Word pagination claim is made.

The combined local nonvisual suite passed 1,591 cases, with three skips and two
optional visual cases deselected, in 184.71 seconds. The retained log is
`citation-review/nonvisual-bangla-order.log` under external staging. Ruff,
formatting, the 11-file mypy gate, diagnostic-catalog synchronization, and
whitespace checks pass. The structural differential corpus still matches
published rc6. Hosted CI qualifies the exact committed Bangla fix separately.
All 13 hosted jobs subsequently passed Bangla commit `de31d53` in
[run 46388292660](https://github.com/TasinAhmed2508/mddocx/actions/runs/46388292660).
The snapshot is retained as `citation-review/ci-de31d53.json` under external staging.

## Native TOC verification and Word field ranges

After the citation changes, the maintained technical report's only remaining
verification differences were its generated TOC title, native field paragraph,
and trailing paragraph. The verifier now derives these expected units from the
effective TOC settings. `verify --toc` matches conversion's CLI option, and source
front-matter settings continue through the shared configuration path.

The existing Word field reader now retains the original begin/end elements and
exposes complete story fields without modifying the XML. Instruction-only callers
reuse that reader. The verifier recognizes complex and simple TOC fields, including
Word-updated results spanning multiple body paragraphs and content-control wrappers.
It checks the configured title, instruction tokens, and content outside the field
boundaries. It does not compare computed TOC entries or page numbers. Unsupported
placements, including a field inside a table, report incomplete coverage explicitly.

Independent edits detect changed commands/ranges/switches, instruction control
characters, missing or literalized fields, missing end markers, changed titles,
unexpected prefix/suffix content, empty added fields, and nested duplicate TOCs.
A stretched field cannot hide source paragraphs. Equations copied into a cached
TOC result are excluded from the body equation match, so an altered body equation
still fails its semantic check. Landscape tables and portrait restoration remain
checked when a TOC precedes the source body.

There are 27 focused TOC cases. The final connected field/caption/template/golden/
verification subset passes 181 cases on Python 3.13. The maintained technical
report now verifies cleanly across 23 units, bringing the reference corpus to five
full matches out of seven. Mermaid panels and full template content remain explicit
incomplete scopes. The detailed report remains
`D:\Project\.mddocx-active-work\citation-review\reference-corpus-verification.json`.
The structural corpus matches the frozen pre-change commit; five paired benchmark
runs preserve the measured DOCX bytes and show 0.3%/2.6% verification overhead on
the two ordinary-report workloads. See [the measurements](PERFORMANCE.md#toc-verification-and-field-ranges).
The final full suite and hosted checks qualify the exact committed code separately.

The final local nonvisual run passed 1,618 cases, with three skips and two optional
visual tests deselected, in 187.85 seconds. The retained log is
`D:\Project\.mddocx-active-work\citation-review\nonvisual-toc-final.log`.
Ruff, formatting, the existing 11-file mypy gate, diagnostic-catalog synchronization,
and whitespace checks pass. The pre-change structural differential corpus matches.
These are Unreleased verification changes; they do not alter the published rc6
archives or claim computed TOC pagination has been checked. Hosted CI qualifies
this final source revision separately.
All 13 hosted jobs subsequently passed TOC commit `05b4112` in
[run 46391710486](https://github.com/TasinAhmed2508/mddocx/actions/runs/46391710486).
The snapshot is retained as `citation-review/ci-05b4112.json` under external staging.

## Title-page, abstract, and native date verification

Expected generated front matter now has one source-side builder for title/subtitle
roles, author and organization paragraphs, static/native date templates, page
breaks, abstract heading/body, keywords, and the existing TOC units. It uses the
effective configuration and does not render a package. The DOCX reader preserves
native field commands instead of flattening variable fields into cached text.
Title/subtitle roles distinguish those paragraphs from ordinary body text. The
conversion and verification CLIs share front-matter argument definitions.

Static text, field instructions, switches/formats, order, and title-page breaks
are checked. Computed date/property values, physical layout, and pagination remain
outside the checked scope. Hidden Word TOC/caret bookmarks do not replace required
source heading bookmarks; deleting the source bookmark still reports drift.
Source equation matching now reads equations outside cached fields and text boxes,
so unrelated cached/drawing math cannot disable checks of an edited body equation.

The read-through also reproduced inconsistent handling of XML-invalid characters
in field-template text, cached placeholders, and core document properties. Those
paths now reuse the existing XML text sanitizer at the output boundary. The caller's
Unicode configuration is retained. Ordinary valid input does not change its output.

The 53 focused cases cover complete and optional front matter, fallback titles,
all supported date-template field families, edited text/roles/breaks/commands/
formats, missing field ends, simple fields, updated caches, hidden bookmarks,
multiline text, mixed Bangla/English with disabled/Unicode/SutonnyMJ output,
matching CLI/front-matter settings, section-scoped captions and landscape
restoration, cached/text-box equation isolation, and text/property sanitization.
The final connected subset passes 224 cases on Python 3.13. Ruff, formatting, the
existing 11-file mypy gate, diagnostic-catalog synchronization, and whitespace
checks pass. The seven-case structural corpus matches frozen `05b4112`.

Five paired fresh-process measurements on ordinary reports retain identical DOCX
bytes and show about 0.7%/1.7% verification overhead. These are coverage changes,
not a conversion-speed claim. The runner and samples are retained at
`D:\Project\.mddocx-active-work\citation-review\benchmark_front_matter_reader.py`
and `benchmark-front-matter.json`. The final full suite and hosted checks qualify
the exact committed implementation separately. Template and Mermaid verification,
the broader source review, and final release qualification remain open work.

The final local nonvisual suite passed 1,671 cases, with three skips and two optional
visual tests deselected, in 199.25 seconds. The retained log is
`D:\Project\.mddocx-active-work\citation-review\nonvisual-front-matter-final.log`.
The final connected Python 3.13 subset passed 224 cases. The raw benchmark inputs
and outputs use valid text; the subsequent sanitization correction changes behavior
for XML-invalid text and retains ordinary input unchanged. Exact-commit hosted CI
qualifies the final changes separately. The changes remain Unreleased, and no new
Word pagination or computed-field-value check is claimed.

All 13 hosted jobs subsequently passed front-matter commit `be185de` in
[run 46396484289](https://github.com/TasinAhmed2508/mddocx/actions/runs/46396484289).
The snapshot is retained as `citation-review/ci-be185de.json` under external staging.

## Inherited template headers and footers

The continued template review reproduced content loss when header/footer overrides
unlinked an existing section or a newly generated landscape section. Unlinking creates
a blank Word part; only the configured text was then added, dropping inherited
secondary paragraphs, tables, logos, and links. Clearing the overridden paragraph
also removed its bookmark markers, breaking references to those template targets.
A header/footer containing only a table failed when selecting its nonexistent first
paragraph.

The shared header/footer path now copies the inherited story before applying the
first-paragraph override. It retains namespace bindings and relationships, remaps
relationship IDs, and assigns distinct names and IDs to copied bookmarks. Existing
references keep their original template targets. Bookmarks in the replaced paragraph
remain around the new content. Table-only stories receive a paragraph without losing
their table. Initial template sections and later source sections share the document's
bookmark namespace, and renderer reuse resets the temporary allocation state.

Twenty focused cases pass on Python 3.12. They cover default, first-page, and even-page
headers and footers; original continuous sections and new landscape sections; retained
text, tables, image bytes, links, bookmarks, and unchanged template input; table-only
stories; repeated renderer use; serial/parallel byte reproducibility; and rebuilding
v34 project caches that contain the reproduced content loss. The project engine is
now v35. Ruff, formatting, the existing 11-file mypy gate, diagnostic-catalog
synchronization, and whitespace checks pass. The full nonvisual run and exact-commit
hosted matrix qualify the final changes separately.

The former local Python 3.13 environment now points to a missing workstation
interpreter; it did not run this new subset. Hosted CI retains the supported Python
3.11–3.13 platform matrix. This change remains Unreleased. It fixes the demonstrated
producer defects; independent template verification, Mermaid verification, the broader
source review, and final release qualification remain open. No new Word-rendered
pagination or visual-layout qualification is claimed.

The final local nonvisual suite passed 1,691 cases, with three skips and two optional
visual tests deselected, in 331.58 seconds. The retained log is
`D:\Project\.mddocx-active-work\citation-review\nonvisual-template-stories.log`.
The structural corpus is included in that run and retains its existing expected
output. Exact-commit hosted CI qualifies these changes separately.

All 13 hosted jobs subsequently passed header/footer commit `ab74006` in
[run 47064270649](https://github.com/TasinAhmed2508/mddocx/actions/runs/47064270649).
This includes the supported Python/platform matrix, clean archive smoke tests,
and the optional Linux visual job. The snapshot is retained as
`citation-review/ci-ab74006.json` under external staging.

## Native hierarchy with template heading styles

The adjacent heading review reproduced loss of native Word outline hierarchy when
a Markdown heading was mapped to a custom paragraph style with no outline level.
The source `## Source heading` kept the mapped visual style but had no effective
`w:outlineLvl` on its paragraph or style ancestry. Preserved canonical heading
styles could likewise supply the wrong level or explicitly mark headings as body
text. The independent reproduction is retained as
`citation-review/probe_mapped_heading.py` under external staging; its current JSON
result records the corrected zero-based level `1` for the source level `2`.

Source, abstract, and bibliography headings now use the same paragraph creation
path. It reads the existing style hierarchy and adds a paragraph outline level only
when needed to retain the Markdown level. Existing template style definitions,
fonts, and formatting remain unchanged. Bibliography heading reuse now reads native
paragraph/style hierarchy instead of guessing from the style name, so mapped custom
headings do not cause duplicate References headings. The project engine is now v36
to rebuild output cached before this correction.

Seventeen focused cases cover all six source levels with mapped and preserved styles,
missing/incorrect/body outline levels, correct and incorrect style inheritance,
unchanged style definitions and template bytes, generated abstract/bibliography
headings, explicit bibliography heading reuse, and rebuilding a v35 cache that
reproduces the defect. The connected heading/citation/structural subset passes 72
cases on Python 3.12. The existing structural corpus retains its expected output.
Ruff, formatting, the 11-file mypy gate, diagnostic-catalog synchronization, and
whitespace checks pass. The final full nonvisual run and exact-commit hosted CI
qualify these Unreleased changes separately. Independent template verification
remains incomplete; this is evidence of native output structure, not of Word's
computed TOC entries or page layout.

Five paired fresh-process runs compare the heading change with frozen `ab74006`
on an ordinary 100-heading report. All ten runs produce identical 37,155-byte DOCX
files. Median conversion time is 1.7324 seconds before and 1.6728 seconds after;
this small difference is not treated as a speedup claim. The runner and raw samples
are retained as `citation-review/benchmark_heading_hierarchy.py` and
`benchmark-heading-hierarchy.json` under external staging. These measurements check
the added hierarchy lookup on ordinary output, not template layout or end-to-end
release performance.

The final local nonvisual suite passed 1,708 cases, with three skips and two optional
visual tests deselected, in 722.59 seconds. The retained log is
`D:\Project\.mddocx-active-work\citation-review\nonvisual-template-headings.log`.
All 37 new template story/hierarchy cases are included. The static checks above
passed on the final source; exact-commit hosted CI qualifies this heading change
separately. The longer full-suite duration is not used as a conversion benchmark.

All 13 hosted jobs subsequently passed `fa00fcb` in
[run 47067038679](https://github.com/TasinAhmed2508/mddocx/actions/runs/47067038679).
The snapshot is retained as `citation-review/ci-fa00fcb.json` under external staging.

## Independent native outline reading and built-in Word heading mappings

Independent edits reproduced a false full match: changing a source heading's
paragraph `w:outlineLvl` to another level or body text still verified cleanly while
its style ID retained a familiar name. Inspection used a related prefix guess and
missed genuine headings using arbitrary custom style IDs. Those guesses have been
replaced with a package-side paragraph style reader. Expected source levels still
come from the normalized AST; reading the actual package does not render a document
or mutate its parsed XML.

The reader follows the document's styles relationship, including renamed parts and
relative/absolute internal targets. It resolves paragraph overrides, inherited
paragraph styles, declared default paragraph styles, and document defaults, caching
resolved style chains. Missing or cyclic used hierarchies, invalid levels, external
styles, duplicate paragraph style IDs, and multiple styles relationships produce
`VERIFY304` with the affected document, styles, or relationships part. External
styles are never fetched. Ordinary changed levels produce content drift under the
existing diagnostic codes. The feature matrix and README describe this checked scope.

Microsoft Word adds an important implementation rule: its built-in Heading 1–9
levels cannot be changed by direct paragraph formatting. See
[Microsoft's Paragraph.OutlineLevel reference](https://learn.microsoft.com/en-us/office/vba/api/word.paragraph.outlinelevel).
An isolated read-only Word 16.0 probe confirmed that a built-in Heading 1 paragraph
with stored outline level 9 remains level 1. A custom style honors the corresponding
body-text override. The reader therefore recognizes Word's exact reserved built-in
heading names and reports conflicting stored overrides as incomplete coverage.
Heading-like arbitrary IDs do not acquire that special behavior.

The probe also exposed a producer defect: mapping source level 2 to built-in
Heading 1 kept Word level 1 despite the previously emitted paragraph override.
For a mapping to a different built-in level, rendering now creates a custom style
based on the mapped style with the correct source outline level. This retains the
mapped appearance and original template definitions. The styles are created only
when needed, cached per render and mapped target, and allocated with distinct names
and IDs. Header STYLEREF fields reference the actual derived heading style. Dynamic
extension mappings, caller configuration, renderer reuse, and serial/parallel byte
reproducibility remain covered. The v37 project engine rebuilds affected older output.

The final focused heading/verification subset passes 51 cases, including 34 new
cases since `fa00fcb`. Besides the producer cases, independent package edits cover
direct and inherited level changes, custom names/IDs, renamed styles parts,
declared defaults, explicit body text, invalid/cyclic/missing/ambiguous hierarchies,
affected-part diagnostics, offline external-style handling, and nonmutation of XML.
The earlier connected suite passed 216 cases before the final built-in correction;
the full nonvisual run qualifies the final combined implementation separately.
Ruff, formatting, diagnostic synchronization, the existing 11-file mypy gate, and
a separate mypy check of the new reader pass on the final source.

Word 16.0 independently opened three generated documents mapping all six source
levels through built-in Heading 1, Heading 6, and Heading 9. All 18 paragraphs retained
native levels 1–6 and the mapped Georgia font. Updating each section-title header
field returned `Heading 1`, confirming its derived-style target. The eight additional
small probes covered built-in versus custom overrides and paragraph/document defaults.
The runner, DOCX fixtures, and results are retained outside the checkout as
`citation-review/make_word_outline_probe.py`, `read_word_outline_probe.ps1`,
`word-outline-probe/`, and `word-outline-probe-result.json`. Documents were opened
read-only and closed without saving; the empty owned automation instance was closed.
These are native property and field-result checks, not page-layout or PDF-export checks.

Five final-source paired benchmark runs retain identical DOCX bytes on both ordinary
report workloads. Verification overhead is about 2.1%/6.0% in those samples; conversion
medians are 0.6554/0.7019 seconds and 0.7499/0.7785 seconds. This accuracy change has
measured checking cost and is not claimed as a speedup. See the full measurements
and limits in [PERFORMANCE.md](PERFORMANCE.md#native-outline-reading).

The final local nonvisual suite passed 1,742 cases, with three skips and two optional
visual tests deselected, in 716.19 seconds. The retained log is
`D:\Project\.mddocx-active-work\citation-review\nonvisual-native-heading-final.log`.
It includes the final 51-case heading subset, package/API/CLI compatibility checks,
and the maintained structural corpus. Static checks pass on the final source;
exact-commit hosted CI qualifies the combined changes separately.

All 13 hosted CI jobs passed on `e5ab820` in
[run 47111930542](https://github.com/TasinAhmed2508/mddocx/actions/runs/47111930542),
including the Python 3.11–3.13 platform matrix, clean-package smoke jobs, and optional
Linux visual job. The retained job snapshot is `citation-review/ci-e5ab820.json`.
This qualifies that commit, not the subsequent style-type validation changes.

The changes remain Unreleased. Full template and Mermaid verification, the broader
source review, and final release qualification remain open work.

## Paragraph-style type validation and expected-template failures

The continued review reproduced bare `ValueError` failures when a canonical paragraph
style was mapped to the existing character style `Strong` or table style `Table Grid`.
The mapping validator previously checked only whether a target existed. Required
canonical styles in templates could likewise have incompatible types: preservation
could leave those definitions in place, while refreshing them could fail later with
an attribute or assignment error.

The shared style-type check now reports fatal `TEMPLATE402`, the expected/actual types,
the mapped or canonical style name, remediation, and the template path when available.
It checks mapped targets before style creation and required canonical definitions
before preserving or refreshing them. Paragraph mappings remain paragraph-only as
documented by `StyleMapConfig`; unrelated character/table styles remain supported.
The existing missing-target warning policy still falls back to the canonical style,
and does not make an existing incompatible type recoverable.

Offline verification now validates its expected template and style settings before
comparing source content. It opens a private document solely to validate settings;
expected source units still come from the AST and the actual output is read independently.
Missing, unsupported, or unreadable expected templates fail with the existing package/
configuration codes and a path, rather than being mistaken for content drift or a
partial match. Valid template contents retain their explicit incomplete-coverage finding.
No office process, network access, or DOCX publication is used for this validation.

Missing-style diagnostics now also identify their template. Separate literal
diagnostic declarations let the generated catalog discover both `TEMPLATE201` and
`TEMPLATE401`, which the earlier conditional constructor omitted. Capability checks
assert their severities and remediation alongside the new `TEMPLATE402` entry.

A separate Word probe reproduced an inheritance defect: a paragraph heading based
on a character style with outline properties was treated as a heading by the
converter, but Word ignored the character-style base and reported body text.
The shared producer helper now traverses only paragraph-style bases. Read-only Word
16.0 checks reported outline level 10 before the fix and level 1 afterward for the
same source heading, without changing the template. Regression tests also cover a
table-style base and rebuilding the affected v37 project output.

The focused suite passes 51 cases; the combined template-type, heading hierarchy,
and native outline subset passes all 102 cases on the final source. It covers both incompatible target kinds, stock
and supplied templates, both missing-target policies, strict and recovery conversion,
preserved/refreshed canonical styles, valid character/table definitions, retained
caller settings and template bytes, previous-output preservation, serial/parallel
batch diagnostics, conversion/verification JSON errors and exit 2, capability catalog
publication, and invalid expected templates with output validation enabled or disabled.
The project v38 engine rebuilds v37 cached output that predates the type checks;
repeated failing rebuilds preserve the previous DOCX and cache bytes.

The earlier connected style/template/verification subset passed 108 cases. Before
the paragraph-base correction and final catalog/location cases, the full nonvisual
suite passed 1,788 tests, with three skips and two optional visual tests deselected,
in 863.83 seconds. Its retained log is
`citation-review/nonvisual-template-style-types.log`; that result does not qualify
the subsequent source changes. Ruff,
formatting, diagnostic-catalog synchronization, whitespace checks, the existing
11-file mypy gate, and the native-reader mypy check pass. The final full nonvisual
suite passed 1,793 tests, with three skips and two optional visual tests deselected,
in 866.44 seconds. The retained log is
`citation-review/nonvisual-template-style-final.log`. The exact-commit hosted matrix
qualifies the combined implementation separately.
These changes later shipped in 1.5.0. The broader source review continues; the final
publication section below records the qualified template/Mermaid scope and limits.

## Source reachability screening, 2026-12-04

The refreshed Python inventory contains 128 source files, 26,377 lines, and 962
function definitions. A read-only AST scan follows ordinary/relative imports,
implicit parent-package imports, and literal dynamic imports from the public
package, module command, and collision-safe launcher. Its 712 import edges leave
no source module unreachable from those entry points. A name-reference screen
including Python tests and scripts finds no private function name appearing only
at its definition. No lexical scope contains repeated function/class definitions.
Ruff independently checks unused imports and locals.

The runner and complete inventory are retained outside the checkout at
`citation-review/source_reachability_review.py` and
`citation-review/source-reachability-review.json`. These checks find candidates;
they do not prove runtime reachability of each branch, dynamic hook, or shared
method name. Strings/comments can also retain a name after its caller is removed.
No source was deleted on the basis of this scan. The manual behavior review and
verification work remain open.

## Effective page margins and section rotation

The continued layout review reproduced two configuration defects. With A4 landscape,
115 mm left/right margins were rejected against the 210 mm portrait width even
though they fit the 297 mm landscape width. Conversely, 110 mm top/bottom margins
were accepted against the portrait height and produced a landscape section with
no positive content height. The owned reproduction and original results remain at
`citation-review/reproduce_landscape_margins.py` and
`citation-review/landscape-margin-baseline.json` outside the checkout.

The shared margin validator now uses the selected page orientation at the compiler
boundary. Section configuration reuses the same check with actual Word dimensions
and margins, including custom preserved template geometry, explicit rotation, and
automatic landscape tables. An invalid content rectangle remains fatal with
`CONFIG401` in recovery mode. The v39 project engine retries cached v38 output made
before section geometry was checked; failure preserves previous output and cache.
The legacy template-default regression disables the later margin check only while
seeding its historical v27 output, keeping that reproduction faithful.

Twenty-five new cases cover A4/Letter, both orientations, exact width/height limits,
valid native table widths, offline verification of valid configured documents,
strict/recovery rotation failures, automatic landscape, template preservation
versus explicit page replacement, and repeated project rebuild failure safety.
The connected margin/template/layout subset passed all 52 cases. The existing
12-file mypy check, Ruff, formatting, and diagnostic synchronization pass. The final
combined nonvisual suite passed 1,818 tests, with three skips and two optional visual
tests deselected, in 281.46 seconds. Its retained log is
`citation-review/nonvisual-page-margin-final.log`. The hosted matrix qualifies the
exact committed revision separately.

The owned reproduction now accepts the valid wide margins and rejects the invalid
landscape height with `CONFIG401`; its corrected results are retained separately as
`citation-review/landscape-margin-fixed.json`. The seven structural corpus snapshots
match frozen `daf9a3d` for ordinary inputs, including normalized text, native-object
counts, field instructions, and relationship summaries. The runner's retained output
is `citation-review/differential-page-margins.log`. This is structural compatibility
evidence, not a new page-layout or performance measurement.

Hosted run `47170153160` for `daf9a3d` exposed a separate test defect on Linux 3.12:
the internal renderer reuse test compared ZIP timestamps before service finalization.
The failure log shows differing timestamp bytes, with the package payloads otherwise
equal. That test now forces distinct ZIP dates and compares all uncompressed parts,
including styles and content. The existing public serial/parallel conversion test
retains its byte-identical finalized-output assertion. The corrected test and the
25 new margin cases pass together. No product reproducibility setting was changed.

## Template verification reproductions before implementation

Four owned fixtures established the remaining behavior independently from the
source audit. They are retained at `citation-review/template-verification-cases/`,
with runner `reproduce_template_verification.py` and report
`template-verification-baseline.json`. Conversion preserves their header/footer
text and original body/note content. Before this implementation, verification reported blanket `VERIFY304`.
It additionally misreported retained template body text as added content, expected
an unreserved source bookmark despite a colliding header bookmark, and assigned new
source notes IDs from 1 despite existing template notes. These were confirmed
verification gaps; producer preservation checks alone did not establish their repair.

The implementation scope required independent expectations for retained template
content, reserved names and note IDs, effective sections, header/footer overrides
and inheritance, and native objects and relationships. Template math/chart objects
must not shift source-object comparisons. Merely suppressing the incomplete-coverage
finding or ignoring retained template content would not satisfy this scope.

## Retained template content and configured Word stories

The current implementation builds expectations from the input template's parsed
package and the effective configuration. It independently reads the actual DOCX;
it never renders an expected document or fetches a resource during verification.
The four owned reproductions now verify cleanly. Historical results remain in
`template-verification-baseline.json`; the current separate report is
`template-verification-fixed.json`, under the external citation-review staging area.

Checked content includes retained body paragraphs and tables, native heading roles,
bookmark names and ranges, original and new note IDs/content, embedded image bytes,
and native math structure. Existing template objects cannot shift source equation
or chart comparisons. Header/footer checks cover inheritance, all three story
variants, retained secondary content, configured text and field instructions,
visibility settings, effective page dimensions, and margins. The same configured
story checks apply without an input template. Field caches and automatic Word TOC
or caret bookmarks remain excluded from independent source-content expectations.

Two adjacent defects were reproduced and repaired. Section header/footer references
form a repeated choice group in the [OOXML schema excerpt](https://python-docx.readthedocs.io/en/latest/dev/analysis/features/header.html#schema-excerpt);
the validator now accepts interleaving while still rejecting references after page
properties. Note inspection and schema checks follow relationship targets and
native story roots, so renamed parts keep their equation/note counts and duplicate
ID/order checks. The v40 project engine retries old cached output; a regression
seeds the old bypass, detects duplicate note IDs, and preserves previous DOCX/cache
bytes on each failed rebuild. Malformed numeric template geometry now fails during
shared loading with source-located `DOCX301` and remediation.

Conversion and verification share header/footer argument definitions and settings,
including page-number fields, first/even stories, and page-setup replacement. Four
negative reproductions showed that configuring only a first/even story cleared the
default story through the CLI. The shared configuration builder now leaves that
default content intact. CLI parity checks cover both supplied templates and default
documents, and verification leaves the output bytes unchanged.

The focused CLI/template/front-matter/style/release-contract run passed all
113 cases. Ruff, formatting, diagnostic synchronization, and the extended 13-file
mypy subset pass. The previous committed margin revision `997eeac` passed all 13
hosted jobs in [run 47173220691](https://github.com/TasinAhmed2508/mddocx/actions/runs/47173220691);
its snapshot is `citation-review/ci-997eeac-final.json`. That hosted result does not
qualify this subsequent implementation. The first full nonvisual run passed 1,892
tests, with three skips and two optional visual tests deselected, in 350.23 seconds
(`nonvisual-template-cli-qualified.log`).
An earlier development run exposed twelve outdated blanket-coverage assertions
and one task-checkbox reader regression; both were corrected before the 113-case
run. The task fix preserves checkbox state separately from its displayed glyph.

A subsequent edge-case review found that a retained endnote's linked image could
be reported as fully checked when new notes used footnotes. It also established
that changing an external image URL was not reported as drift. Ten cases now cover
body/header/footer/footnote/endnote pictures with both source note settings. They
require explicit incomplete coverage for unchanged external content, detect changed
URLs, and forbid network access. The note fix checks the retained other note type
once, and native image signatures include external targets alongside embedded bytes.
Red-case logs remain at `template-linked-story-before.log` and
`template-linked-url-before.log`. The connected template/story/general-verification
run passed all 170 cases (`template-linked-story-connected.log`). The final combined
nonvisual suite after these changes passed 1,901 tests, with three skips and two
optional visual tests deselected, in 368.60 seconds. Its log is
`nonvisual-template-stories-final.log`; no source changed during that run. Ruff,
formatting, diagnostics synchronization, and the 13-file mypy subset also passed.
Hosted CI and release-archive qualification of this change remain separate gates.

The refreshed static source screen covers 129 Python modules; no module is
unreachable from the public entry points, no private definition has only one name
reference, and no lexical scope has duplicate definitions. Its full inventory is
`source-reachability-template-qualified.json` (27,372 lines, 990 functions, 727
import edges). A second AST check found no immediate statements following an
unconditional return/raise/break/continue and no dead literal-constant if branches;
its report is `source-dead-blocks-template-qualified.json`. Both CI and release
workflows now enforce the locally passing 13-file typing subset, including the
native style reader and new template snapshot module. These are conservative screens, not
proof that every branch is live, and they did not justify deleting source files.

The newly rerun structural reference corpus is clean for six of seven cases
(`reference-corpus-template-stories-final.json`). Mermaid remains incomplete and
currently also produces an added-content finding. Retained template charts/workbooks,
tracked changes, embedded objects, legacy drawings, ambiguous mapped roles, and
implicit final section geometry remain explicitly outside complete verification
coverage. External image contents are not fetched. These structural results do not establish
visual layout, computed Word field values, a finished whole-code audit, a new
performance improvement, or qualification of a subsequent release artifact.

An additional native Word 16.0 check opened all four owned templates and their
converted reports read-only, exported eight one-page PDFs, and rasterized them with
the bundled Poppler at 144 dpi. Every page was inspected: retained header/footer
placement and introduction/note text remained visible, the source content followed
in order, and the report's two notes appeared with distinct native numbering. No
clipping or overlap was observed in these simple cases. The helper checked unchanged
input hashes and closed only its own Word instance. Results and page-review limits
are retained at `template-word-render/results.json` and `visual-review.json`; the
runner is `render_template_cases_word.ps1`. The bundled Windows runtime does not
contain LibreOffice, so this evidence uses Word's PDF export, not a LibreOffice pass.
It does not qualify complex table layouts, mixed scripts, arbitrary templates, or
the complete optional visual suite.

## Flowchart planning, semantic bindings, and source preservation

The template-verification commit `f1a3527` passed all 13 hosted CI jobs in
[run 47189811708](https://github.com/TasinAhmed2508/mddocx/actions/runs/47189811708),
including the platform/Python matrix, three package jobs, and optional Linux visual
job. The final snapshot is `citation-review/ci-f1a3527-final.json`. This result
qualifies that commit; the subsequent flowchart changes require their own gates.

Flowchart panel planning now runs without Pillow drawing or Word package mutation.
Rendering and independent verification consume the same parsed source plan and
effective section geometry. Native alternative text retains node IDs, labels,
shapes, direction, and connections. Each PNG carries a deterministic, structured
semantic binding; the verifier checks it independently from the native description,
alongside image readability/dimensions, panel sequence, continuation breaks, editable
node/condition legends, captions, and cross-references. Missing metadata remains an
explicit incomplete scope. These checks do not establish that raster pixels agree
with their binding, font legibility, routing quality, or actual Word pagination.
Other Mermaid families retain explicit incomplete verification coverage.

The source review reproduced three producer defects. The pixel budget was applied
to the virtual canvas before cropping, rejecting a 350-node diagram even though
every allocated panel fit the budget. It now applies to each actual allocation;
oversized panels and source/node/edge limits remain enforced. A greedy labeled-edge
regex lost the middle node of `A --> B --> C` and failed chained text labels. One
chain lexer now preserves those nodes and labels. Finally, solid, undirected,
dotted and thick links produced identical pixels. Their operator kinds now survive
parsing, semantic descriptions, legends, short strokes and long routed connections.
The distinction follows the [documented link syntax](https://mermaid.js.org/syntax/flowchart.html).
The v41 project engine rebuilds older diagram output once.

Red-case evidence is retained at `flowchart-verification-before.log`,
`flowchart-chains-before.log`, `flowchart-edge-styles-before.json`, and
`flowchart-edge-styles-red.log`. The final focused flowchart/golden/release-contract
run passed 77 cases. It includes independent DOCX/PNG edits, swapped panel assets,
stripped binding metadata, Unicode and SutonnyMJ descriptions/legends, template and
automatic landscape geometry, cache rebuilds, serial/parallel byte reproducibility,
CLI parity, and pixel probes for short and routed link styles. The metadata fixture
now records native image alternatives and each diagram binding. A test-development
pixel probe was isolated from a second incoming arrowhead so its undirected-link
assertion measures the intended edge.

Nine paired cases against frozen `f1a3527` produced identical decoded pixels and
editable legends across all 43 ordinary directed panels, including reverse and
multilingual cases. The runner and report are `compare_flowchart_pixels.py` and
`flowchart-pixel-differential.json`. Link-style and chain corrections intentionally
change previously incorrect output. Ruff, formatting and the expanded 14-file mypy
subset pass; both hosted workflows enforce that subset. The combined nonvisual
suite passed 1,955 tests, with three skips and two optional visual tests deselected,
in 385.64 seconds (`nonvisual-flowcharts-final.log`). No implementation changed during
that run. Source-to-DOCX reference verification now covers all
seven maintained cases within their documented structural scope; that is distinct
from visual or arbitrary-template qualification.

## 1.5.0 release preparation

At the owner's request, the accumulated improvements are being merged into `main`
and prepared as stable GitHub release `1.5.0`. Package/import versions and installation
examples select 1.5.0; the active checkout is renamed to `mddocx-1.5.0`. GitHub
publication uses a non-`v` tag and a manually dispatched release workflow, preserving
the GitHub-only publication scope. All 13 release-boundary contract tests pass;
both console commands and `python -m mddocx` report 1.5.0 after the editable install
was refreshed at the renamed path. Archive installation and hosted release checks
must pass before publication; this preparation note does not claim they have passed.
The remaining whole-source review, unsupported verification scopes, and v2 work stay
open independently from this release milestone.

## Final multilingual proof and publication candidate

PR #3 merged the accumulated work into `main` at `f2c8976`. That initial candidate
passed all 13 main CI jobs and all nine release-matrix jobs plus its archive build.
Its exact wheel and source archive each passed 155 installed regression cases in
separate Windows environments. Those files remain preserved outside the project;
the release was still an unpublished draft when the independent video proof found
a further verifier defect.

A real SutonnyMJ Bangla/English report converted and rendered in Word, but `verify`
raised `IndexError` in the dependency's run-end reorder lookahead. Decoder guards
now prevent that over-read without changing reph restoration. NUL guards are used
because the decoder collapses consecutive space padding, which would truncate the
last character. Nine exact glyph/Unicode roundtrips and an API/CLI report regression
cover the failure and independent edited-text drift. The connected Bangla/styled-run/
verification subset passed all 101 cases. The original proof now verifies with
seven checked units and no findings or diagnostics.

The final candidate also corrects secondary PowerShell, source, unattended and
repair installation examples to select the GitHub 1.5.0 channel. Workspace agent
instructions now require completing main-branch delivery and public release checks,
and retain the GitHub-only publication policy. CI uploads its already smoke-tested
archives at the end of each package job, allowing the complete 13-job matrix and
exact-archive qualification to share one source revision instead of repeating a
second nine-job matrix. Final archive checks and publication records follow that
candidate; the initial candidate's results are not substituted for them.

## Verified stable 1.5.0 GitHub publication

[Stable 1.5.0](https://github.com/TasinAhmed2508/mddocx/releases/tag/1.5.0) was published
on 2026-12-04 and is returned by GitHub's Latest release API. The annotated tag
resolves to `ebc5ae9d7731cd750eb294fa2677fb711069691e`. PR #3 merged the accumulated
improvements into `main`; the final decoder, installation and delivery follow-up
is included in that tagged commit. PyPI was not published.

All 13 jobs passed for the exact final revision in
[CI run 47311716212](https://github.com/TasinAhmed2508/mddocx/actions/runs/47311716212):
the full nonvisual suite and quality checks across Python 3.11–3.13 on Windows,
Linux and macOS, three platform package jobs, offline Linux container checks, and
the optional Linux visual job. The exact archives were downloaded from the Linux
package job after its smoke checks; no archive was rebuilt or changed afterward.
Separate fresh Windows environments installed the wheel and source archive,
resolved the package and bundled Node within their own prefixes, and passed doctor,
both console commands, module CLI parity, conversion/verification smoke, `pip check`,
and all 179 installed structural/flowchart/template/release/Bangla regression cases.

The published archives are:

- Wheel, 444,063 bytes: `c754dcc6fb56162ad267881bd013511625ca6f2d31aed2ee6e9195549e9958f9`.
- Source archive, 561,652 bytes: `d454e85a08212e7fac553ec612d831897666f65c933cb0d065d9d1bdaf45192c`.

All seven reference cases verify using the installed wheel. The actual unchanged
Bangla/English video proof also verifies with seven checked units and no findings.
After publication, all four public assets were downloaded and matched their qualified
local bytes and GitHub SHA-256 digest fields. The remote tag target and Latest/stable
flags were checked independently. An anonymous wheel download returned HTTP 200 with
the expected 444,063 bytes and hash. Public qualification and checksums are attached
to the release; the full private evidence is retained outside the project at
`D:\Project\.mddocx-active-work\release-1.5.0-final`, including
`publication-verification.json` and both `qualification-*.json` reports.

The product explainer is now a 75-second 1080p/30fps H.264/AAC review deliverable at
the original root video path. It retains the equation, merged/repeating-table,
portrait/landscape and image scenes, and adds actual Word-rendered Bangla/English
output with a native table. Source/AST remain Unicode, with Bijoy applied at the
DOCX boundary; the proof contains 32 SutonnyMJ and 29 Aptos runs and no embedded
images. The native page, encoded keyframes, full MP4 decode and browser playback/
seeking checks passed. The parent inspected the contact sheet and added-scene frames.
The old root video is preserved in the external v3 stage. The new video hash is
`a6e293788bbe34088dc42c95160206009096f9a14dce72917b0630439b91097b`.
The inserted sentence uses a matched-loudness local voice; human review of the
voice transition remains appropriate. Video review evidence is retained at
`D:\Project\.mddocx-active-work\mddocx-video-review-v3\VIDEO_REVIEW.md`.

This publication completes the requested default-branch/GitHub delivery milestone.
The broader manual code review, advanced verification scopes and v2 roadmap remain
open; neither a clean structural corpus nor this release proves universal layout
or every possible equation/diagram input.

## 1.5.1 rendering audit candidate

Three parallel reviews traced the resource, table and math paths through their
callers, policies and tests. The resource review covered network validation,
resolution, preparation, media inspection, models and paths, including automatic
image promotion and figure emission. It corrected valid PNG metadata being mistaken
for SVG, uncaught interrupted HTTP bodies, and international image URLs bypassing
the URL normalization already used by Markdown links. Actual HTTP request assertions
cover Unicode redirects, queries, existing escapes and omitted fragments. Private
host and invalid-scheme checks still run before a network opener is constructed.

The table review read the grid planner, layout-table parser, Markdown/HTML table
parsers, native table renderer and imported-table renderer. HTML paragraph endings
now separate following inline text, including native linked paragraphs. Whitespace
inside nested formatting cannot create duplicate separators, and explicit breaks
remain distinct. Invalid paragraph nesting in inline formatting preserves the
literal source with TABLE202 instead of silently joining text. Twenty-one focused
cases cover text, formatting, links, fallback and independently edited DOCX breaks.

The math review read preflight, normalization, macros, the basic parser, converter,
validation and both rendering surfaces. It corrected TeX comments leaking into
native math, a lossy roman-font alias, and baseline derivative apostrophes in the
basic engine. Known invalid-script diagnostics from MathJax now stop a conflicting
fallback interpretation. An independent review found and corrected a missing-argument
prime case before integration. Ninety-three focused tests passed. The guard does
not make the Python fallback a general TeX validator; a font declaration between an
existing base and its script remains unsupported there, while MathJax handles it.

The text-surface review corrected missing callout titles before nonparagraph blocks,
applied script fonts to labels, and applied direction to definition terms and bodies.
The independent verifier now expects those titles in source order and detects their
deletion. The duplicated list-specific label branch was consolidated into the shared
nonparagraph path. These reviews did not justify deleting a source module or dynamic
public hook. The wider manual review remains open.

A one-page native Word 16.0 review confirmed HTML table line boundaries, native link
and text formatting, title-before-heading/equation order and SutonnyMJ Bangla output.
It exposed a separate alignment defect: automatic bidi paragraphs carried `jc=right`
and appeared at the physical left margin. Six controlled native Word paragraphs
confirmed that Word mirrors justification with bidi enabled: `left` and `start`
produce physical right alignment; `right` and `end` produce physical left alignment.
This agrees with the paragraph properties affected by
[Microsoft's BiDi definition](https://learn.microsoft.com/en-us/dotnet/api/documentformat.openxml.wordprocessing.bidi).
The automatic reading-start policy now emits `left` under bidi, preserving explicit
paragraph alignment. Raw control documents, PDFs, bounds and page images are retained
outside the checkout in `maintenance-1.5.1`. Fresh producer output and final source
qualification are tracked separately from this reproduction.

Parsed-AST revision parser14 and project engine v42 rebuild older results once.
Regression coverage seeds an old HTML-cell AST and checks the corrected line break,
independent verification and byte-identical subsequent cache reuse. The workstation's
isolated tool and ordinary Python installation were updated from the qualified public
1.5.0 wheel: both console commands, module execution, doctor and CMD shell pass. The
isolated tool's 18 dependencies are compatible. The ordinary shared Python has six
unrelated dependency conflicts; only mddocx was replaced there, with no dependency
upgrades. These local installation checks qualify the published 1.5.0 archive, not
the newer candidate.

The implementation was qualified and published as recorded below. The active
checkout is `mddocx-1.5.1`; published 1.5.0 assets remain unchanged. No performance
improvement or exhaustive visual/TeX coverage is claimed by this audit pass.

## Verified stable 1.5.1 GitHub publication

[PR #4](https://github.com/TasinAhmed2508/mddocx/pull/4) is merged into main at
`baa852af3c8876d8a914b35ee0e1d81ecb20a87c`. Its Git tree matches the qualified
release commit `02cb79ad97f8fbe0774c48d5947c922cb9bdfaf7`. The
[1.5.1 release](https://github.com/TasinAhmed2508/mddocx/releases/tag/1.5.1) is public,
stable and Latest at publication; 1.5.2 supersedes it below. PyPI was not updated.

All 13 jobs in [CI run 47375012711](https://github.com/TasinAhmed2508/mddocx/actions/runs/47375012711)
pass. The nine Python/platform quality jobs passed without reruns; only the macOS
package job was retried after a cancellation before any steps ran. The Linux 3.12
suite reports 2,074 passed, two skipped and two optional visual cases deselected in
398.20 seconds. Ruff, formatting, diagnostic synchronization, the 14-file mypy gate,
doctor and runner-specific performance ceilings pass. The final alignment follow-up
passed 95 connected multilingual/structural/release checks. The earlier local full
suite observation ended without a terminal result during an interrupted session;
it is not claimed as a full local pass.

The exact Linux CI wheel and source archive were downloaded once after successful
package smoke checks. Each was installed in its own fresh Windows Python 3.12
environment and passed 474 installed regressions across 13 files (139.78 seconds
for the wheel, 139.34 for the source archive). Module and bundled Node isolation,
version/command parity, doctor, installed conversion/verification, capabilities and
dependency consistency pass. No archive was rebuilt or modified after qualification.

- Wheel: 445,388 bytes; SHA-256
  `59d3fc368cd0a95b1ebe1ad62a10604a88edb32db279cd415cadd0ec6eaca780`.
- Source archive: 568,394 bytes; SHA-256
  `0d2098436909690bd53709792f1fd9b8f8719b604c9873df0834fa50bb53a82d`.

The seven maintained reference cases verify cleanly within their documented scope.
Independent API checks retain all 94 v1 public names; dependencies and console entry
points are unchanged. Public downloads of both archives, qualification and checksums
match local bytes and GitHub digest fields. An anonymous wheel download returned
HTTP 200 and the expected size/hash. The remote annotated tag target and stable/Latest
flags were checked. Exact evidence is outside the checkout at
`D:\Project\.mddocx-active-work\release-1.5.1-final`.

The fresh final Word 16.0 producer sample confirms physical right alignment of the
Arabic paragraph, preserved table breaks/link/formatting, callout title order and
SutonnyMJ Bangla. It has one native table, two native equations, one hyperlink and
11 SutonnyMJ runs, and verifies across 12 units. Read-only export preserves DOCX
SHA-256 `bc35dccc8ad5d00b615b21dfc793638976dbb90655f7c8caff1a8cb0cb34ba78`.
Changed pixels compared with the preceding proof are restricted to the Arabic line;
all other pixels match. Evidence is under `maintenance-1.5.1` outside the checkout.
This remains a focused page check rather than general visual qualification.

The existing 75-second product video remains at the root review path, with SHA-256
`a6e293788bbe34088dc42c95160206009096f9a14dce72917b0630439b91097b`.
The publication milestone is delivered. The wider manual review, algebraic/layout
qualification, unsupported verification constructs and v2 roadmap remain open.

## Whole-source review after 1.5.1

The bounded manual review now covers all 129 maintained Python source files,
27,819 lines at inventory commit `f886191`. Four review groups read each file in
full, traced connected callers and reproduced suspected defects before editing.
Per-file paths, baseline hashes, reviewed hashes, line ranges and findings are
recorded outside the checkout in
`D:\Project\.mddocx-active-work\source-review-1.5.1`. `coverage.json` checks that
the five review reports cover every inventoried file exactly once. The maintained
MathJax wrapper was reviewed separately; bundled upstream MathJax internals were
excluded. Connected tests and scripts were inspected as needed, without claiming
every repository file received a full manual read.

Confirmed corrections cover code examples modified by source preprocessing, mixed
HTML image/text losses, metadata cleanup boundaries, duplicate plugin transforms,
project include fences and plugin setup, template chart/comment collisions,
structured-text direction, missing math script arguments, Mermaid canvas limits,
list numbering, relationship resolution, accessibility stories/headings, parsed
link collection and stale visual QA page sets. Each has an independent reproduction
and focused regression coverage. The changelog records their user-visible effects.

Three obsolete global source normalizers were removed after searching all callers
and exports. Public configuration fields `CodeConfig.wrap`, `CalloutConfig.enabled`
and `ImageConfig.jpeg_quality` remain accepted for compatibility but currently have
no rendering consumer. They are retained limitations, rather than silently removed
public names. No private-function reachability guarantee is inferred from a
reference-name scan.

The integration snapshot was qualified and published as recorded below.
The completed manual review is not proof of arbitrary TeX support, algebraic
equivalence, raster appearance or pagination. These limits remain explicit in the
feature matrix and the release qualification evidence.

The product demonstration is public in the
[README](https://github.com/TasinAhmed2508/mddocx#watch-the-demonstration), with
the full 1080p video attached to the
[1.5.2 release](https://github.com/TasinAhmed2508/mddocx/releases/tag/1.5.2).
Anonymous playback and both video download hashes were checked separately from
package qualification.

## Verified stable 1.5.2 GitHub publication

[PR #6](https://github.com/TasinAhmed2508/mddocx/pull/6) is merged into main at
`d4ab3474507351a84cbebf7061e01891da5ddf1e`. Its tree matches the qualified release
commit `6ceb68e5d75cf8f2672a273add0a410017d2e9cd`. The
[1.5.2 release](https://github.com/TasinAhmed2508/mddocx/releases/tag/1.5.2) is public,
stable and Latest. PyPI is unchanged.

All 13 jobs in [CI run 47804961813](https://github.com/TasinAhmed2508/mddocx/actions/runs/47804961813)
pass, including Python 3.11–3.13 across Windows/Linux/macOS, three platform package
installations, offline Debian/Alpine conversion and optional LibreOffice visual
checks. Linux Python 3.12 reports **2,271 passed, two skipped and two optional visual
cases deselected in 446.68 seconds**. Ruff, formatting, diagnostic synchronization,
the 14-file mypy subset, doctor and runner-specific benchmark ceilings pass.

The predecessor `aa54360` passed 2,266 local Windows cases but exposed one Linux
HTML recovery difference. The final fix checks complete authored tags and quoted
attributes before recovery. Its 106-case connected local subset passes, followed
by the full final hosted matrix. Earlier candidate archives and preflight failures
remain separate from the qualified publication files.

The exact Linux CI wheel and source archive were downloaded once and installed
into separate fresh Windows Python 3.12 environments. Each passes **496 baseline
and 306 connected/fix regressions**, plus all seven independent reference
verifications. Metadata, both console commands and module execution report 1.5.2;
all 94 v1 public names remain available. Doctor, capabilities, conversion and
dependency checks pass. The installed package and Node runtime are isolated, and
all 132 runtime Python/JSON/MathJax files match the byte-preserved GitHub source
snapshot exactly. The archives were neither rebuilt nor modified after qualification.

- Wheel: 452,612 bytes; SHA-256
  `51d6f78416b7bf125542780960e0f9a4ab7855faf3164bc91ab84a0295714480`.
- Source archive: 590,887 bytes; SHA-256
  `c1bd692016f27325ead3d68ae11dae7bba14f0c22af48451cadea5e563e62e13`.

A fresh two-page proof produced by the installed wheel was exported read-only in
Word 16.0. It displays a native parent bullet and nested 7./8. markers correctly;
retains original/new charts with 7/9 and 99/44 data, both comments, the image,
surrounding HTML prose and SutonnyMJ Bangla/English; and has no visible-text drift
finding. Both rendered pages were inspected. Export preserves DOCX SHA-256
`76ef0b64c38de69dedf2bde29487fa3bde9866d2536c80061c57ef23012d7d7b`.
Comment semantics and retained template chart content still report explicit
incomplete coverage; the proof does not establish general pagination.

The release's five assets—wheel, source archive, qualification report, checksums
and the 75-second 1080p video—were downloaded anonymously and match local SHA-256
values and GitHub digest metadata. The annotated non-`v` tag targets the qualified
commit. Complete evidence remains at
`D:\Project\.mddocx-active-work\release-1.5.2-final-r2`; the maintained-source audit
and five paired performance samples remain under `source-review-1.5.1` outside
the checkout. No causal speedup or universal TeX/layout claim is made.

Both local installations were updated from the qualified wheel: the isolated
console tool and ordinary Python 3.12. Fresh CMD calls to `mddocx --version`,
`mddocx-native --version` and `python -m mddocx --version` all report 1.5.2.
Both doctors pass and all 132 installed runtime files match the exact source
snapshot. The isolated tool's 18 dependencies are compatible. A real CMD shell
run exits cleanly and lists `base.md` in its current folder while excluding a
Markdown file in a nested folder. Shell state for that synthetic check is isolated
from the user's normal preferences. The workspace root contains only the exact
versioned checkout and `mddocx-explainer.mp4`.
