# Document search scaling: source analysis and benchmark protocol

**Status:** research-only; no production optimization is proposed as accepted.

## Source-level observation

At the current source revision, `DocumentStore.search()`:

1. Extracts up to 12 case-folded query terms.
2. Selects document/chunk metadata and chunk text from `document_chunks JOIN documents`.
3. Optionally filters both tables by `workspace_id`.
4. Orders rows by `documents.created_at DESC, document_chunks.ordinal ASC`.
5. Iterates the ordered SQLite cursor in Python, case-folds each chunk, and requires every term to occur as a substring.
6. Stops after collecting the requested number of matches (at most 50).

The only explicit chunk index created by `DocumentStore` is
`idx_document_chunks_document(document_id, ordinal)`. There is no explicit
full-text index in the current implementation. The source therefore exposes a
potential scaling boundary: sparse and no-match queries can inspect the full
workspace-visible chunk set, and the requested ordering may require SQLite
sorting. The cost is not simply “one indexed lookup”.

This is an availability/performance observation, not a correctness or security
finding. The optional workspace predicate remains part of the query and must
not be weakened by any future optimization.

## Benchmark

`benchmarks/benchmark_document_search_scaling.py` imports and invokes the real
`DocumentStore.create()` and `DocumentStore.search()` methods. Each generated
document is shorter than the production chunk size, producing exactly one
chunk. The default scales are 100, 1,000, and 5,000 chunks.

It measures three deliberately different cases:

- **Recent single match:** expected early exit near the beginning of the
  descending-created-at scan.
- **Old single match:** expected scan through almost the entire candidate set.
- **No match:** expected full scan with no result.

The report includes setup time, median and p95 query latency, individual
samples, result counts, and SQLite's unscoped query plan. Timings include the
production method's connection setup. Run on an otherwise idle machine and
repeat on the same SQLite/Python build before comparing revisions.

## What this experiment can and cannot establish

It can characterize the current local lexical-search scaling envelope under a
controlled one-chunk-per-document corpus and expose whether sparse/no-match
queries grow with total chunk count.

It does not model large multi-chunk documents, realistic language distributions,
concurrent writers, multiple workspaces, cold filesystem cache, FTS tokenization,
semantic retrieval, or production hardware. It does not establish a user-facing
latency SLO.

## Optimization decision gate

If sparse/no-match latency grows materially with corpus size, the next
experiment should compare the current implementation with an optional SQLite
FTS5 candidate index while preserving exact current semantics through a final
post-filter:

- all query terms must still satisfy the existing substring predicate;
- workspace filtering must be applied inside candidate retrieval, not after
  leaking cross-workspace candidates;
- deterministic ordering and result limits must remain equivalent;
- chunk create/delete/import/restore paths must keep any derived index atomic
  and rebuildable;
- FTS5 availability must be detected, with the current scan retained as a
  safe fallback unless the project explicitly chooses a hard requirement.

FTS token matching is not automatically equivalent to Python substring
matching. No production FTS migration should be proposed until hard-negative
tests cover punctuation, hyphens, Unicode case folding, partial tokens,
overlapping chunks, and workspace isolation.

## Validation boundary

The benchmark is a standalone research harness. Its output must be attached to
a specific source commit and machine/runtime description. Syntax validation
alone is not benchmark execution. No production code, schema, API, dependencies,
or CI workflow is changed by this research batch.
