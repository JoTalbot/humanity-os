# Document chunk overlap: boundary recall versus context duplication

## Question

What does the current 150-character chunk overlap buy, and how much repeated
source text can it introduce when adjacent chunks are selected into one bounded
answer context?

## Source audit

The current document chunker uses `CHUNK_SIZE = 1,200` and
`CHUNK_OVERLAP = 150`. It advances the next chunk start to the previous end
minus the overlap (with a newline-aware end boundary in the production path).
`DocumentStore.search()` extracts up to 12 query terms and requires every term
to occur in the same chunk. It returns matching chunks in document-recency and
chunk-ordinal order. `AnswerContextBuilder` selects complete chunks, with a
default maximum of 8 chunks and 3 chunks per document, and accounts for the
full excerpt length in its character budget.

These facts imply two competing effects:

- Overlap can preserve a match when query terms fall on opposite sides of a
  chunk boundary: a later chunk may still contain the term immediately before
  that boundary.
- Selecting adjacent chunks can repeat up to the configured overlap for each
  adjacent pair. The repeated text consumes context characters even though it
  adds no new source interval.

This is a mechanism-level observation, not evidence that the current overlap
is too large or too small for real user queries.

## Probe

Run:

```sh
python benchmarks/probe_document_chunk_overlap_tradeoff.py
```

The standard-library probe compares overlaps of 0, 75, 150, and 300 characters
while holding chunk size at 1,200. It reports:

1. Total chunk materialization and duplicated source characters across a
   synthetic 5-chunk document.
2. Duplicate characters in the first three consecutive chunks, approximating
   the builder's default per-document selection ceiling.
3. The fraction of 300 deterministic two-term queries that remain present in
   at least one chunk when one term is placed before the first boundary and the
   other after it.

## Interpretation limits

- The boundary sweep is deliberately synthetic: one fixed boundary, no
  newlines, two marker terms, and distances 1–300.
- It does not measure real retrieval quality, semantic relevance, OCR/parser
  output, multiple documents, workspace/authorship filtering, SQLite query
  cost, API latency, or end-to-end context quality.
- Duplicate characters are a storage/packing accounting measure, not a reason
  to discard a source chunk. Dropping overlapping chunks can remove unique
  information and weaken boundary context.
- The probe does not invoke production `DocumentStore` or
  `AnswerContextBuilder`; its chunk-range logic is intentionally small and
  independently inspectable.
- No production chunk-size, overlap, retrieval, or context-packing change is
  proposed. Adoption would require a representative corpus, query set,
  boundary-sensitive relevance labels, provenance checks, and end-to-end
  context evaluation.

## Executed synthetic results

The probe was executed in the available Python runtime. Results:

| Overlap | Chunks | Materialized chars | Duplicate chars | Duplicate fraction | First-three duplicate chars | Boundary hits |
|---:|---:|---:|---:|---:|---:|---:|
| 0 | 5 | 5,863 | 0 | 0.00% | 0 | 0/300 (0.00%) |
| 75 | 6 | 6,238 | 375 | 6.01% | 150 | 65/300 (21.67%) |
| 150 | 6 | 6,613 | 750 | 11.34% | 300 | 140/300 (46.67%) |
| 300 | 7 | 7,663 | 1,800 | 23.49% | 600 | 290/300 (96.67%) |

For this constructed fixture, the recall-like boundary hit rate rises with
overlap, while duplicated source characters also rise. The 150-character
setting yields 140/300 hits and 750 duplicated characters over the synthetic
5,863-character document. This is not evidence that 150 is optimal: the
fixture has one boundary, fixed marker lengths/positions, no newlines, and no
real corpus or query distribution.

## Research status

The source audit and synthetic probe execution are complete. The probe ran
successfully in the available Python runtime and emitted the table above.
Repository Ruff, pytest, package checks, and exact-head GitHub Actions were
not run or are not confirmed. This remains research-only; production code,
chunking defaults, retrieval, context packing, and policy are unchanged.
