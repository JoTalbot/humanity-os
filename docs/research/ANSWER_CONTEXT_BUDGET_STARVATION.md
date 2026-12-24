# Answer-context candidate starvation × whole-chunk budget

## Research question

How do the fixed candidate window and whole-chunk character budget interact
when the newest matching document contains long chunks but older matching
documents contain shorter chunks?

## Existing source findings

Two earlier source audits on merged main establish separate behaviors:

- `AnswerContextBuilder` requests a bounded candidate set (50 in the inspected
  implementation) before applying its per-document cap (default 3) and
  max-chunk cap (default 8).
- `DocumentStore.search` orders matching chunks by document recency and then
  chunk ordinal. The candidate window can therefore be occupied by one
  document before the builder applies diversity limits.
- The builder preserves complete excerpts. A candidate that exceeds the
  remaining character budget is omitted rather than truncated.

This probe studies the interaction of those already-recorded behaviors. It is
not a new audit of every current source line; re-check the implementation and
exact base SHA before any production change.

## Synthetic experiment

The checked-in stdlib probe models 80 documents with 100 matching chunks each.
The newest document's chunks are 1,200 characters; all older documents'
chunks are 120 characters. Candidates are ordered newest-document-first and
then by chunk ordinal. Selection preserves complete chunks, a 3-chunk
per-document cap, and an 8-chunk total cap.

Run:

```sh
python benchmarks/probe_answer_context_budget_starvation.py
```

Optional sweeps:

```sh
python benchmarks/probe_answer_context_budget_starvation.py --windows 50 100 200 400 800 --budgets 128 512 1200 4096 8000
```

### Structural results

Selected chunk counts (selected document counts in parentheses):

| Character budget | Window 50 | Window 100 | Window 200 | Window 400 | Window 800 |
|---:|---:|---:|---:|---:|---:|
| 128 | 0 (0) | 0 (0) | 1 (1) | 1 (1) | 1 (1) |
| 512 | 0 (0) | 0 (0) | 3 (1) | 4 (2) | 4 (2) |
| 1,200 | 1 (1) | 1 (1) | 1 (1) | 1 (1) | 1 (1) |
| 2,400 | 2 (1) | 2 (1) | 2 (1) | 2 (1) | 2 (1) |
| 4,096 | 3 (1) | 3 (1) | 6 (2) | 7 (3) | 7 (3) |
| 8,000 | 3 (1) | 3 (1) | 6 (2) | 8 (3) | 8 (3) |

The critical interaction is visible at budgets 128 and 512: a top-50 window
contains only 1,200-character chunks from the newest document. All are too
large to fit, so the builder selects zero sources even though older documents
contain 120-character matching chunks that fit. A 200-candidate window reaches
the second document and admits shorter chunks.

At budgets 4,096 and 8,000, the same wider window improves both the number of
selected chunks and document diversity. At budgets 1,200 and 2,400, the
newest document itself consumes the available budget, so widening the window
does not change the result. This demonstrates that over-fetch is not a
universal remedy.

## Interpretation

The two mechanisms can compound:

1. Recency ordering concentrates a fixed candidate window in the newest
   document.
2. Whole-chunk admission rejects candidates that exceed the request budget.
3. Because older documents were outside the retrieved window, shorter chunks
   that could have fit are never considered.

This is a plausible structural starvation mode, not evidence that real users
currently encounter it. The fixture intentionally exaggerates chunk-length
skew and does not model actual corpus distributions, search relevance,
workspace/authorship predicates, query execution plans, concurrency, HTTP
overhead, or provider answer quality. No production latency or capacity claim
is made.

## Follow-up hypotheses, not recommendations

- Bounded adaptive scanning could continue after budget rejections, but must
  impose a strict rows-examined/work ceiling.
- Group-aware or interleaved retrieval could improve document diversity, but
  changes ranking semantics.
- A diagnostic such as `no_chunk_fits_budget_in_candidate_window` could
  distinguish this case from ordinary no-match, but must not reveal hidden
  document existence across workspace or authorship boundaries.

Any implementation experiment must preserve ACL predicates before candidate
exposure, deterministic ordering, source hashes/offsets, whole-chunk
provenance, and fail-closed behavior. It needs exact production-query parity
tests, mixed-length chunker fixtures, rows-examined bounds, and adversarial
workspace/authorship regressions before adoption.

No production behavior change is proposed by this research batch.
