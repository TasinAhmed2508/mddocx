# mddocx 1.5.0rc6

This prerelease improves Word fidelity, template compatibility, failure safety,
and the authoring workflow. It retains the v1 convenience API and strict conversion
policy, with the existing explicit recovery and math-warning options.

## Word content and templates

- Preserve rich hyperlink labels, including emphasis, code, pictures, breaks,
  native equations, and tooltips. Offline verification checks linked equations.
- Apply preserved or mapped template styles and fonts consistently to headings,
  captions, body text, tables, notes, and code. Explicit font settings still win.
- Load DOCX and DOTX templates from one validated byte snapshot. Preserve the
  original template and emit a regular DOCX with retained headers and footers.
- Resolve omitted template geometry consistently, configure every existing
  template section, and restore portrait/landscape sections around wide content.
- Correct unbraced numeric scripts in the basic math engine and reject duplicate
  scripts that previously lost content. Existing warning mode preserves the full
  equation as text with `MATH201`; strict math mode preserves the previous output
  when conversion fails. The equation corpus now tests both engines explicitly.

## Failure safety and diagnostics

- Reserve dependencies across batch outputs and diagnostic reports. Preserve
  per-file warnings before fatal errors and write aggregate JSON/SARIF reports.
- Reject project inputs changed during conversion as `PROJECT830` before replacing
  the output. Cache effective manifest values and diagnostics, track missing inputs,
  and rebuild incompatible project and normalized AST cache entries.
- Treat an unavailable project-cache write as `CACHE403` after a valid DOCX has
  been published. Retain the previous cache and retry on the next build.
- Bound code-highlight ranges before expansion and isolate malformed link URLs.

## Author workflow

- Detect chapters and source edits made during project watch builds, including
  startup changes through the CLI and interactive shell. Ignore generated outputs
  across output renames and retain the last good DOCX after a failed save.
- Detect local input changes before single-file watch dependency tracking finishes,
  including timestamp-preserving changes. Stable inputs do not force another build.
- Publish shell preferences, recent history, and configuration atomically. Skip
  malformed recent records and unavailable outputs, and show source-located config
  errors and returned check/build/watch warnings.
- Remove duplicated AST traversal, template loading, dependency collection, math
  limit emission, temporary-file writing, and diagnostic serialization paths.

## Compatibility and qualification

Python 3.11–3.13 is the supported test matrix across Windows, Linux, and macOS.
The imported version, distribution metadata, both console commands, and
`python -m mddocx` must agree on `1.5.0rc6` in the release archives.

The final local nonvisual suite before the version bump passed 1,515 tests, with
three skips and two optional visual tests excluded. Optional Word/LibreOffice page
evidence remains distinct from structural verification. The maintenance review
records the fixtures, checks, and their limits; CI and exact-archive installation
results accompany the GitHub release.

Five paired project measurements retained identical DOCX bytes, with median forced
build time of 0.752 seconds before and 0.795 seconds after input consistency checks.
Traced Python peak memory remained about 4.6 MiB. This correctness change is not a
speedup; these figures do not include MathJax process memory or predict every workload.
Other measured optimizations and their workloads are recorded in `PERFORMANCE.md`.

This candidate is distributed through GitHub. Stable PyPI installation remains a
separate release channel. The broader maintenance review and staged v2 interface
work remain active; this release does not claim unrestricted TeX or universal
layout compatibility.
