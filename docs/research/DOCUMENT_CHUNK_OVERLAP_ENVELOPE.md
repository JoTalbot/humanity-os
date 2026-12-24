# Research: newline-sensitive document chunk overlap envelope

## Question

How much does the current newline-aware chunk boundary rule change chunk count and duplicated chunk text across different line widths?

## Source observation

At the inspected `main` revision, `DocumentStore._chunk_ranges()` uses a nominal 1,200-character chunk size and 150-character overlap. Before accepting a full-size boundary, it searches backward for the last newline in the latter 600 characters of the candidate chunk and cuts immediately after it. This is a deterministic readability heuristic, not a paragraph-aware or token-aware splitter.

## Probe

Run:

```sh
python benchmarks/probe_document_chunk_overlap.py
```

The dependency-free probe mirrors the current range algorithm and measures 1,000,000-character synthetic documents with no newlines and fixed line widths from 50 to 1,500 characters. It checks that ranges begin at zero, end at the source length, remain in bounds, and overlap rather than leave gaps. It reports chunk count, total retained chunk characters, amplification, min/max chunk length, and local chunking time.

## Observations

Python 3.13 synthetic run, 1,000,000 source characters:

| Layout | Chunks | Retained chunk chars | Amplification | Min–max chunk chars |
|---|---:|---:|---:|---:|
| No newlines | 953 | 1,142,800 | 1.1428x | 400–1,200 |
| 50-char lines | 953 | 1,142,800 | 1.1428x | 449–1,200 |
| 600-char lines | 1,666 | 1,249,750 | 1.2497x | 601–1,149 |
| 601-char lines | 1,664 | 1,249,450 | 1.2494x | 602–751 |
| 700-char lines | 1,429 | 1,214,200 | 1.2142x | 549–850 |
| 1,000-char lines | 1,000 | 1,149,850 | 1.1499x | 1,001–1,150 |
| 1,199-char lines | 1,043 | 1,156,300 | 1.1563x | 332–1,200 |
| 1,200-char lines | 1,042 | 1,156,150 | 1.1562x | 601–1,200 |
| 1,500-char lines | 1,000 | 1,149,850 | 1.1499x | 901–1,200 |

The strongest tested amplification was about 1.25x at line widths around half the nominal chunk size. The heuristic did not exceed the configured 150-character overlap as an explicit overlap parameter, but newline snapping changes the stride and therefore total retained text. A small final chunk can occur when the final source remainder is shorter than the overlap-adjusted step.

## Interpretation and limits

- These results describe a mirrored range algorithm on synthetic fixed-width lines, not a production corpus or a measured database footprint.
- Retained chunk characters are an upper-level proxy only; they exclude SQLite row/index overhead, Python object overhead, UTF-8 byte width, and downstream context selection.
- Wall-clock values are local microbenchmarks and are not a capacity claim.
- The 600/601-character cases are adversarially aligned to the lower edge of the newline search window; real documents have mixed line lengths.
- No change to chunk size, overlap, parser output, citation offsets, or production code is recommended from this probe alone.

## Follow-up gate

If chunk-storage cost becomes material, measure representative owner-approved documents and actual persisted row/page counts before considering a change. Any alternative splitter must preserve exact source slices, stable offsets and hashes, source-locator overlap semantics, and citation verification. Evaluate grapheme-safe boundaries separately; this probe does not replace the Unicode-boundary research.

## Scope

Research only. No production runtime, schema, tests, dependencies, auth/ACL/workspace policy, or CI workflow changed.
