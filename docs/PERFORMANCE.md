# Performance gate

`mddocx benchmark` renders a deterministic synthetic technical document containing headings, paragraphs, lists, equations, links, and tables, then runs structural inspection.

```bash
mddocx benchmark --sections 100 --max-seconds 15 --max-peak-mb 512
```

The command exits non-zero if the configured time, traced Python-memory, or structural gate fails. CI should use thresholds appropriate to its runner and track results over time rather than interpreting one workstation result as a universal benchmark.

CI measures small (1 section), medium (20 sections), and large (100 sections) documents. The small
and medium corpora keep a 30-second/512-MiB ceiling on every runner. The large corpus uses a
30-second budget on Linux and a 60-second budget on macOS and Windows, because the hosted macOS
and Windows runners are substantially slower: on 2026-09-30 the large corpus measured 33.7 seconds
on macOS and 44.7 seconds on Windows while Linux stayed inside the 30-second budget. The 512-MiB
memory ceiling is enforced everywhere.

Script classification is ASCII-fast-pathed. `is_rtl_text`, `has_cjk`, and `has_complex_script`
return after a single C-level scan when the text is ASCII, so per-run script detection costs the
same order of magnitude as a simple length check for Latin-only documents.

A Windows Python 3.11 qualification run on 2026-09-09 measured the small corpus at 0.366 seconds
and 2.8 MiB peak traced memory, and the large corpus at 8.949 seconds and 4.3 MiB. These values
are an observed stabilization baseline, not a promise for every machine; the CI ceilings are the
enforced release budget.

## Roadmap integration baseline

Measured on Windows with Python 3.11.15 and Node 26.13.0 on the same environment. Each
elapsed figure is the median of five runs. Peak memory comes from a separate run with
Python allocation tracing. Use `scripts/roadmap_benchmark.py --runs 5` with `PYTHONPATH`
pointing at each checkout's `src` directory to reproduce the measurements.

| Workload | 1.4.3 median | Ordered OOXML integration | Peak Python memory, 1.4.3 to integration | DOCX bytes, 1.4.3 to integration | Math engines observed |
| --- | ---: | ---: | ---: | ---: | --- |
| 20 mixed sections | 2.972 s | 2.961 s | 3,154,001 to 3,148,368 | 38,906 to 38,899 | MathJax, mddocx-basic |
| 60 × 24 table | 1.406 s | 1.537 s | 3,528,195 to 3,518,823 | 40,978 to 40,982 | — |
| 20 distinct equations | 1.331 s | 1.395 s | 2,926,271 to 2,926,722 | 35,143 to 35,144 | MathJax, mddocx-basic |
| 40 repeated equations | 0.189 s | 0.208 s | 2,921,530 to 2,919,442 | 35,163 to 35,164 | MathJax |
| 61-node Mermaid flowchart | 0.386 s | 0.414 s | 3,516,572 to 3,514,210 | 193,047 to 193,048 | — |
| Project with eight includes | 0.139 s | 0.147 s | 2,935,550 to 2,934,329 | 35,148 to 35,149 | — |

The seven normalized corpus snapshots match 1.4.3. Package hashes differ after ordered
OOXML emission changes the arrangement of properties. The corpus records text, native
structures, fields, and relationships independently of package bytes.

Five alternating pairs on the integration branch measured MathJax batching at **1.3733 s
to 0.2013 s** for distinct equations and **3.0194 s to 0.5481 s** for the mixed report.
Output was byte-identical with batching enabled and disabled. The shared ZIP finalization
prototype measured **0.1429 s to 0.1348 s** for a document with a native note and four
charts. It stayed below the 10% adoption threshold and was removed.

## Release candidate table rendering

In five alternating pairs on Windows, using Python 3.12.10 and Node 26.13.0,
resolving the paragraph style once per table reduced the median conversion time for
the 60 × 24 table from **1.5094 s to 0.7709 s** (49%). The mixed workload went from
**0.5378 s to 0.4916 s**. Each workload produced identical DOCX bytes in all ten runs.
The measurements compare the change against commit `52938bc` using a fresh Python
process per run and exclude interpreter startup from the timed conversion.

## Large equation batches

Five paired runs on Windows with Python 3.12 and the same Node.js runtime
compared the current candidate with released commit `5198533`. The workload
contains 160 distinct inline equations from `x^{0}+1` through `x^{159}+1`.
Chunking the requests reduced median compilation time from **11.6446 s to
0.5427 s**. The 20-section mixed report measured **0.5164 s and 0.5143 s**,
respectively. Each workload produced byte-identical DOCX files across all runs.

For 600 distinct fractions with `latex2mathml` on the same Python version,
removing the redundant OMML cache reduced retained Python allocations from
366,536 to 120,489 bytes under `tracemalloc`. The combined OMML SHA-256 matched
commit `889a360`. This measurement covers Python allocations in the converter.

## Chemistry equations

On Windows with Python 3.12, five alternating pairs of strict conversions rendered
40 distinct reactions of the form `\ce{n H2 + O2 -> n H2O}` for `n` from 1 to 40.
Grouping the reactions into one bundled MathJax request reduced median conversion
time from **3.560 s to 0.316 s**. Both modes produced byte-identical DOCX files.

The 20-section mixed report measured **0.586 s to 0.573 s** across five alternating
pairs, comparing commit `e32a386` with the chemistry changes. All outputs matched byte
for byte.

## Imported tables

Five alternating pairs on Windows with Python 3.12 parsed the same CSV of 8,000 rows
and 32 columns. Each run averaged 12 parses. Compared with commit `82e93e8`, median
parser CPU time per parse fell from **0.0573 s to 0.0404 s**. Peak traced Python
memory per parse fell from **20.73 MiB to 15.79 MiB**. The parsed datasets matched.

Microsoft Word laid out an 84-row, eight-column survey in **seven pages with compact
Report-theme cells**, down from nine pages with body paragraph spacing. Both exports
contain all 84 record IDs exactly once, with repeated table headers and portrait
pages before and after the landscape section.

Five alternating pairs on Windows with Python 3.12 compared direct grid emission
against `c5f7070`. For a 160-row, ten-column HTML table with twenty merged
eight-row by four-column groups, median conversion fell from **0.6186 s to 0.5458 s**
(11.8%). A dense 60 × 24 table measured **0.7944 s and 0.8110 s**, and the
25-section mixed report measured **0.4724 s and 0.4763 s**, respectively. Each
workload produced byte-identical DOCX output across all ten runs.

## Markdown math scanning

Five alternating pairs on Windows with Python 3.12 compared the shared delimiter
scanner with commit `7ffe9cf`. For `build_benchmark_markdown(500)`, median math
normalization went from **20.11 ms to 10.83 ms**, averaging 12 normalizations per
process after warming up. Whole-source parsing went from **250.18 ms to 226.75 ms**.
The 50-section mixed report rendered in **822.68 ms and 823.46 ms**, respectively,
and produced identical DOCX bytes across all ten runs.

## Repeated Python-only alignments

On Windows with Python 3.12 and Node.js disabled, five alternating pairs of
strict conversions generated documents with 160 occurrences of the same
two-pair alignment containing a nested matrix and a fraction. The median
conversion CPU time was **0.484 s with the math cache disabled** and **0.281 s
with it enabled**. All ten DOCX files were byte-identical.

## Paragraph style lookup

Five alternating pairs on Windows with Python 3.12.11 compared the style cache against
commit `56e5e85`, timing `Compiler().compile_string(source)` in a fresh process per run.
The table and mixed report use the existing roadmap workloads. The heading stress test
joins 2,000 blocks of `f"## Checkpoint {i}\n\nOne short result."` with blank lines.

| Workload | Before | After | DOCX bytes |
| --- | ---: | ---: | ---: |
| 2,000 headings and paragraphs | 4.905 s | 1.972 s | 60,987 |
| 20 mixed sections | 0.571 s | 0.493 s | 38,895 |
| 60 × 24 table | 0.807 s | 0.791 s | 40,982 |

All ten DOCX files for each workload had the same SHA-256 hash.

## Math preflight

Five alternating pairs on Windows with Python 3.12.11 and bundled MathJax compared
`inspect_math` against commit `fefb31a`. Each process inspected a Markdown document
containing 80 distinct inline equations from `x^{0}+1` through `x^{79}+1`. The median
time decreased from **5.672 s to 0.201 s**. The JSON report matched byte for byte.
The 20-section mixed conversion measured **0.497 s to 0.491 s**, with identical
DOCX bytes across the ten runs.

## Native note parts

Five alternating pairs on Windows with Python 3.12.11 compared compilation against
commit `1f49ec1`. The report contains eight text footnotes and eight body images. The
images are 1200 × 800 JPEGs generated from `Random(417).randbytes(1200 * 800 * 3)`
in sequence and encoded at quality 88.

Loading notes into the Word package before serialization reduced median time from
**1.059 s to 0.847 s**. Both versions produced 6,420,007-byte DOCX files, and the notes
and embedded image bytes matched. Relationship IDs and content-type declaration order
account for the different archive hashes. Both documents verified.
The 20-section mixed workload measured **0.513 s to 0.520 s** with identical DOCX bytes.

## Boxed and annotated equations

Five alternating pairs on Windows with Python 3.12.11 compared the expanded MathJax
batching against commit dbf64cb. Each run used a fresh Python process, the same
Node runtime, and strict math conversion. Timings exclude interpreter startup.
The synthetic workload is available as the technical_math case in the roadmap runner.

| Workload | Median before | Median after | MathJax requests before | MathJax requests after |
| --- | ---: | ---: | ---: | ---: |
| ChatGPT export with 200 equations | 7.910 s | 1.313 s | 95 | 10 |
| 80 distinct boxed formulas with fractions, Greek symbols, and labels in text | 6.364 s | 0.311 s | 80 | 1 |
| 20-section mixed report | 0.448 s | 0.447 s | 1 | 1 |

Every run produced byte-identical DOCX output for its workload. Batches still use the
128-equation bound. Equations with tags and other commands that may affect neighboring
equations continue to run separately.

## Integrals and large operators

Five alternating pairs on Windows with Python 3.12.11 compared the same renderer
with the batching allow-list from 2b5eb66 and with the expanded allow-list. The
large_operator_math case in the roadmap runner uses 32 distinct equations with
integrals, thin spaces, and sums with explicit side limits.

| Workload | Median before | Median after | MathJax requests before | MathJax requests after |
| --- | ---: | ---: | ---: | ---: |
| 32 integrals paired with sums | 2.837 s | 0.267 s | 32 | 1 |
| 20-section mixed report | 0.477 s | 0.487 s | 1 | 1 |

Each before and after run produced identical DOCX bytes for its workload.

## Planned paragraph properties

Five alternating pairs on Windows with Python 3.12.11 compared the ordered
paragraph-property writes and schema-order check with `985ec5d`. Each run used
a fresh process and timed the conversion after interpreter startup. The stress
document contains 6,000 level-two headings, each followed by a short paragraph.

| Workload | Median before | Median after |
| --- | ---: | ---: |
| 6,000 headings and paragraphs | 8.988 s | 7.583 s |
| 20-section mixed report | 0.572 s | 0.550 s |

Each workload produced identical DOCX bytes across all ten runs.

## Batch dependency protection

Five alternating paired runs on Windows/Python 3.12 compared the dependency
preflight with published rc5 commit `4d1033d`. Each fresh process converted 20
reports using the Report theme, headings, a native table, nested lists, and a code
block. No external math engine or remote resources were used. Timings exclude
interpreter startup; a separate conversion measured peak traced Python memory.

| Workers | rc5 median | With preflight | Peak Python memory before/after |
| --- | ---: | ---: | ---: |
| 1 | 2.656 s | 2.687 s | 8.05 / 8.15 MiB |
| 2 | 2.117 s | 2.197 s | 8.76 / 9.16 MiB |

Each report produced identical DOCX bytes across all ten samples at each worker
count. The measured increases of 1.16% and 3.76% are the cost of reserving known
dependencies across the batch before publication. This comparison does not
establish a speedup. The exact runner and samples are retained in
`D:\Project\.mddocx-active-work\batch-dependency-review\benchmark_batch.py` and
`benchmark.json`.

The same 20-report inputs are maintained as the `batch_serial` and `batch_parallel`
workloads in `scripts/roadmap_benchmark.py`. Point `PYTHONPATH` at either candidate's
`src` directory and run `python scripts/roadmap_benchmark.py --runs 1 --only batch_serial
--only batch_parallel` for each fresh process in an alternating comparison. For batch
workloads, `output_bytes` and `sha256` cover the concatenated DOCX files in result order;
file reading and hashing are outside the measured conversion time and memory sample.

## Project input consistency checks

Five alternating paired runs on Windows/Python 3.12 compared the consumed-input
checks with `b6d294a`. Each sample used a fresh process, the same dependency versions,
and the same owned project directory: eight includes, 64 equations, native tables,
eight uses of a local PNG, mixed scripts, and a 100-row BOM/CRLF CSV data table.
Timings exclude interpreter startup. Each sample also checked its unchanged cache
20 times; a separate sixth pair measured traced Python peak memory.

| Measurement | Before | With input checks |
| --- | ---: | ---: |
| Median forced build | 0.752 s | 0.795 s |
| Median up-to-date check | 6.56 ms | 6.59 ms |
| Traced Python peak | 4.63 MiB | 4.64 MiB |
| DOCX size | 39,809 bytes | 39,809 bytes |

All twelve documents have identical bytes; the observed engine is `mathjax-sidecar`.
The 5.8% forced-build increase is the measured cost of this correctness change, not
a speedup. The comparison caught and removed an avoidable 10 MB allocation when
snapshotting a small image; reads now use bounded chunks. Traced Python memory
does not include the MathJax subprocess or represent total process peak memory.
The exact runner and samples remain outside the checkout in
`D:\Project\.mddocx-active-work\project-snapshot-review\benchmark.py` and `benchmark.json`.

## Citation lookup and bibliography ordering

Five alternating paired runs on Windows/Python 3.12.10 compare citation commit `3333222`
with the frozen source of published `1.5.0rc6` (`3a9e875`). Each sample uses a fresh
process, identical installed dependencies, and times work after interpreter startup.
A separate sixth pair measures traced Python peak memory. The numeric workload
formats 5,000 distinct citations and their bibliography directly through the database;
it measures that subsystem, not complete DOCX conversion.

| Workload | rc6 median | With citation plan | Peak Python memory before/after |
| --- | ---: | ---: | ---: |
| 5,000 numeric citations and entries | 0.3475 s | 0.0140 s | 1.92 / 2.15 MiB |
| 20-section mixed DOCX report | 0.5086 s | 0.5027 s | 4.19 / 4.25 MiB |

Dictionary lookups replace repeated linear scans of citation order. The direct
citation workload improves by 96.0%, with additional memory for the number map.
The mixed report is effectively unchanged (1.15% lower median); this does not
establish a general conversion speedup. The direct workload's formatted output is
294,460 bytes, and the mixed DOCX is 38,888 bytes. Their respective SHA-256 values
match across all twelve samples. The mixed report uses `mathjax-sidecar`; the direct
citation workload uses no math engine. Traced Python memory excludes subprocesses.
The runner, raw timings, hashes, and peak samples are retained at
`D:\Project\.mddocx-active-work\citation-review\benchmark_citations.py` and
`benchmark.json`.

## TOC verification and field ranges

Five alternating paired runs on Windows/Python 3.12.10 compare the TOC field-reader
changes with frozen commit `de31d53`. Each fresh process first converts its owned
source, then times ten in-process verification calls. The table reports medians
across those five process samples. A separate sixth pair measures one verification
call's traced Python peak memory. Interpreter startup and conversion are outside
the verification timing.

| Workload | Before verification | With field ranges | Python peak before/after |
| --- | ---: | ---: | ---: |
| 20-section mixed report | 79.84 ms | 80.10 ms | 2.54 / 2.54 MiB |
| 20-section report with many native fields | 71.62 ms | 73.48 ms | 2.36 / 2.36 MiB |

The observed verification increases are 0.3% and 2.6%; this is a coverage change,
not a speedup. The corresponding conversion medians are 0.5214/0.5188 seconds and
0.4324/0.4351 seconds. Their DOCX files are 38,888 and 38,214 bytes, respectively,
with identical SHA-256 values across all twelve samples per workload. Verification
uses the in-process structural checker; traced Python memory excludes native XML
allocations and subprocesses. The runner, import-path assertions, raw samples, and
hashes are retained outside the checkout in
`D:\Project\.mddocx-active-work\citation-review\benchmark_toc_reader.py` and
`benchmark-toc.json`.

## Front-matter verification and equation isolation

Five alternating paired fresh-process samples on Windows/Python 3.12.10 compare
the front-matter verifier with frozen commit `05b4112`. As in the TOC comparison,
each process compiles its source before timing ten verification calls; a separate
sixth pair measures traced Python peak memory for one call.

| Workload | Before verification | With front-matter reader | Python peak before/after |
| --- | ---: | ---: | ---: |
| 20-section mixed report | 80.76 ms | 81.33 ms | 2.54 / 2.54 MiB |
| 20-section report with many native fields | 71.50 ms | 72.74 ms | 2.36 / 2.36 MiB |

The observed increases are 0.7% and 1.7%; no speedup is claimed. Each workload's
DOCX bytes and hashes match across all twelve samples: 38,888 bytes for the mixed
report and 38,214 bytes for the report with many fields. Verification uses no
external renderer; traced Python memory excludes native XML allocations and
subprocesses. The runner, raw samples, import-path assertions, and hashes remain
outside the checkout in
`D:\Project\.mddocx-active-work\citation-review\benchmark_front_matter_reader.py`
and `benchmark-front-matter.json`.

## Native outline reading

Five alternating paired fresh-process samples compare the native outline reader
and mapped-heading correction with frozen `fa00fcb` on Windows/Python 3.12.10.
Each process compiles its source, then times ten offline verification calls.
A separate sixth pair measures traced Python memory for one verification call.

| Workload | Before verification | Native outline reader | Conversion before/after |
| --- | ---: | ---: | ---: |
| 20-section mixed report | 106.07 ms | 108.32 ms | 0.6554 / 0.7019 s |
| 20-section report with many native fields | 128.90 ms | 136.59 ms | 0.7499 / 0.7785 s |

The observed verification overhead is 2.1% and 6.0%, and the conversion medians
increase by 7.1% and 3.8% in these workstation samples. No speedup is claimed for
this coverage correction. Timing varied with workstation load; these results do
not establish release-wide throughput. Median measured compilation CPU times are
0.5313/0.5781 seconds and 0.5938/0.6406 seconds. Traced verification Python peaks
remain about 2.53 MiB and 2.36 MiB; they exclude native XML allocations and
subprocess memory.

Each workload produces identical DOCX bytes across all twelve samples: 38,888 bytes
for the mixed report and 38,214 bytes for the field-heavy report. These ordinary
reports exercise the new reader but do not require derived styles. The runner,
import-path assertions, raw samples, CPU timings, and output hashes are retained at
`D:\Project\.mddocx-active-work\citation-review\benchmark_native_heading_final.py`
and `benchmark-native-heading-final.json`. Earlier development samples remain
separate from this final-source comparison. Native Word property and header-field
checks qualify the derived-style cases independently; they are not performance or
page-layout measurements.

## Source-fidelity candidate after 1.5.1

Five alternating pairs compare the exact 1.5.1 source (`02cb79a`) with the
source-fidelity candidate, using one Python environment and the same dependencies,
runner and bundled Node v24.19.0. Each side starts in a fresh interpreter. Each
workload has a timed conversion and a separate traced-memory conversion.

| Workload | 1.5.1 median | Candidate median | Median change |
| --- | ---: | ---: | ---: |
| Mixed report | 0.7748 s | 0.8085 s | +4.35% |
| Wide table | 1.1631 s | 1.0459 s | -10.08% |
| Unique equations | 0.2922 s | 0.2962 s | +1.37% |
| Repeated equations | 0.2979 s | 0.3076 s | +3.26% |
| Mermaid | 0.5905 s | 0.5765 s | -2.37% |
| Project includes | 0.2580 s | 0.2068 s | -19.84% |

Individual paired ratios vary substantially; these are observed medians for a
fidelity correction batch, not a causal speedup claim. All five same-source output
hashes match. Baseline/candidate bytes match except for the mixed report, whose
size changes from 38,888 to 38,862 bytes with the intentional numbering-order
correction. Engines are unchanged: equation workloads use `mathjax-sidecar`.
Memory measurements cover traced Python allocations, excluding native allocations
and subprocess memory. Per-workload peaks, sizes, hashes, dependency versions,
source hashes and all raw pairs remain under
`D:\Project\.mddocx-active-work\source-review-1.5.1\paired-performance`.

The only source-file change during measurement was a feature-matrix documentation
update. Python and JavaScript bytes remained unchanged. Subsequent candidate
version/cache revision changes require their own release checks; no timing result
is inferred for an unmeasured rendering change.
