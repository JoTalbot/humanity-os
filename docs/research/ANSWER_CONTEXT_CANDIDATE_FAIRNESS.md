# Answer-context candidate-window fairness

## Question

Can the current candidate cap starve otherwise matching documents before
`AnswerContextBuilder` applies its per-document diversity limit?

## Source audit

On the inspected `main` source, `AnswerContextBuilder.build()` calls
`DocumentStore.search(..., limit=50)`. The store accepts a maximum limit of
50 and orders matching chunks by `documents.created_at DESC, chunk.ordinal
ASC`. Only after that fixed window is materialized does the builder enforce
`per_document_limit` (default 3), `max_chunks` (default 8), and the total
character budget.

This ordering creates a candidate-window starvation mode: if the newest
document alone contributes at least 50 matching chunks, the builder sees no
candidate from any older document. It keeps at most three chunks from that
document and marks the other 47 as omitted. Older matching documents are not
listed as omitted because they were never retrieved.

This is a source-level behavior analysis. It does not establish that a
real-world workspace currently exhibits the pathological distribution.

## Probe

`benchmarks/probe_answer_context_candidate_fairness.py` creates an in-memory
SQLite fixture with 80 documents and 20 matching chunks per document. It
preserves the production ordering and the current all-terms matching and
selection rules, then compares candidate windows of 50, 100, 200, 400, and
800. The output includes selected chunk/document counts, omitted candidates,
context characters, and p50/p95 elapsed time.

Run:

```sh
python benchmarks/probe_answer_context_candidate_fairness.py
```

Optional repeat count:

```sh
python benchmarks/probe_answer_context_candidate_fairness.py --repeats 30
```

## Expected structural result

With 20 matching chunks per document and the newest document first:

- Window 50: only the newest document is visible; per-document limit retains
  3 chunks, so the context contains 3 chunks from 1 document.
- Window 100: 3 chunks from each of 2 documents can be selected.
- Window 200: the 8-chunk context ceiling is filled from 3 documents.
- Larger windows cannot increase the selected count under this request budget.

The checked-in probe asserts these structural outcomes and deterministic
selection. Timings are diagnostic only; they are not production latency
estimates. The synthetic SQL fixture does not include authorship predicates,
concurrent writers, actual HTTP overhead, or full document-store setup.

## Candidate mitigations to evaluate

1. **Bounded over-fetch:** retrieve a larger candidate pool, then apply the
   per-document cap. This is simple but increases scan/materialization cost and
   still has a finite starvation boundary.
2. **Interleaved/group-aware retrieval:** fetch a bounded number per document
   in recency order, then interleave document candidates. This offers a clearer
   diversity contract but changes ranking semantics and needs careful SQL
   and ACL parity.
3. **Keyset-paginated candidate scan:** continue scanning until the context is
   full or a strict work budget is reached. This preserves current ordering,
   but needs stable cursor semantics and explicit limits on rows examined.

No production change is proposed by this research batch. Any adoption should
preserve workspace and authorship filtering, deterministic order, exact source
hashes/offsets, whole-chunk inclusion, and the current fail-closed access
boundary. Add tests for adversarial chunk distributions and verify the number
of rows examined, not only the final context size.
