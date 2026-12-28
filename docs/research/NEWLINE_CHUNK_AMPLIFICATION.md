# Research: newline-aware chunking amplification

## Question

How much can the current newline-aware chunk-range algorithm amplify chunk
count and duplicated text when line breaks repeatedly occur at the earliest
eligible boundary?

## Source audit

On `main` HEAD `9fe4453a88126792cc05bd3fba72ea0df1249a87` (source blob `9d10318f40e8e21902139bd54fc27d5a7f94391d`), `DocumentStore._chunk_ranges()` uses
`CHUNK_SIZE = 1,200` and `CHUNK_OVERLAP = 150`. For a non-final chunk it
searches for the last newline in the second half of the nominal chunk. If one
exists, the chunk ends immediately after that newline; the next chunk begins
150 characters before that end.

A newline at the first eligible offset can produce a 601-character chunk,
rather than a nominal 1,200-character chunk. The effect is deterministic from
the range algorithm, but its frequency in real documents is unknown.

## Prototype and fixture correction

The standard-library-only probe mirrors the range algorithm and compares:
- text with no newlines (nominal-size baseline);
- synthetic text placing one newline at the earliest eligible offset of
  successive search windows;
- source lengths of 100,000, 500,000, and the 1,000,000-character document
  limit.

The initial fixture was too dense: it placed newlines every 451 characters.
Because production uses `rfind()`, a later newline in the same search window
won, so the fixture did **not** exercise the earliest eligible boundary as
claimed. The fixture was corrected to place newlines every 600 characters.
This makes the first newline in each successive search window the selected
boundary. This correction is important: it changes the observed amplification
from roughly 16.6% to roughly 25%.

## Executed synthetic results

Executed the corrected probe algorithm with Python 3.13.5 in the available
Python runtime. The following results are deterministic counts from the
synthetic fixtures, not production corpus measurements.

| Source chars | Fixture | Chunks | Mean chunk chars | Duplicated chars | Duplication / source |
|---:|---|---:|---:|---:|---:|
| 100,000 | no newlines | 96 | 1,190.10 | 14,250 | 14.25% |
| 100,000 | earliest eligible newline | 166 | 751.51 | 24,750 | 24.75% |
| 500,000 | no newlines | 477 | 1,197.90 | 71,400 | 14.28% |
| 500,000 | earliest eligible newline | 833 | 750.06 | 124,800 | 24.96% |
| 1,000,000 | no newlines | 953 | 1,199.16 | 142,800 | 14.28% |
| 1,000,000 | earliest eligible newline | 1,666 | 750.15 | 249,750 | 24.98% |

For the 500k and 1m adversarial fixtures, the algorithm produces about 1.75x
as many chunks as the no-newline baseline. Duplicated text approaches 25% of
source length, versus about 14.3% in the baseline. The 100k result has a larger
tail effect because the final chunk is shorter.

## Interpretation and limits

A higher chunk count can increase the number of `document_chunks` rows and
the amount of text materialized for downstream search/context selection. It
may also change candidate-window composition. This probe does not measure
SQLite insert/index cost, FTS5 behavior, query latency, memory, or answer
quality, and it does not establish that real PDFs, DOCX files, or prose have
this newline distribution.

The adversarial fixture is a boundary-case stressor, not typical prose. No
production optimization is recommended from it alone. Before changing chunking
policy, evaluate representative Ukrainian and English documents, preserve
source offsets/locators, compare retrieval relevance, and measure persistent
SQLite/FTS5 size and query performance. Potential mitigations such as
minimum-progress constraints or paragraph-aware fallback require separate
retrieval-quality and provenance validation.

## Evidence status

- Source-level algorithm was inspected on the recorded base commit.
- The corrected probe algorithm was executed for all six fixture/size pairs.
- The checked-in CLI itself, Ruff, repository pytest, package checks, and
  exact-head CI have not been run or confirmed in this connector-only batch.
- No production corpus, latency, memory, storage, or retrieval-quality claim
  is made.
- No production code, schema, tests, dependencies, CI workflows, or retrieval
  behavior changed.
- R21 is complete as a synthetic research result; CI and independent review
  remain separate gates.
