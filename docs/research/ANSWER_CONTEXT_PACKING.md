# Research: bounded answer-context packing and document concentration

## Question

Does the current greedy context packer preserve useful source diversity when the
retrieval candidate list is concentrated in a few recently created documents?

## Source observations

Inspected `main` at `3a679d0a33502533e0450abcec6478fd5a7d2947`:

- `DocumentStore.search()` returns at most 50 candidates and orders them by
  `documents.created_at DESC, document_chunks.ordinal ASC`. It scans in that
  order and accepts chunks only when every case-folded query term is a substring.
- `AnswerContextBuilder.build()` walks that ordered list greedily. It stops
  selecting at `max_chunks` (default 8), caps each document at
  `per_document_limit` (default 3), and applies a character-count budget.
- This builder is a context-only endpoint. The separate `DocumentAnswerService`
  uses `DocumentStore.prepare_context()`; this probe does not claim the builder
  controls the provider-backed answer route.

These are source-level observations, not evidence that a live user's context is
currently biased or that the two context paths behave identically.

## Probe

Run:

```sh
python benchmarks/probe_answer_context_packing.py
```

The dependency-free synthetic fixture creates 10 documents with 5 ordered chunks
each (50 candidates). Two early chunks per document are labelled relevant. Every
excerpt is 80 characters. The selection budget is 8 chunks / 640 characters and
the per-document limit is 3. It compares:

1. The current greedy walk over the recency-grouped candidate list.
2. A round-robin-by-document ordering that preserves within-document order,
   followed by the same packing limits.

The script reports selected chunk count, selected document count, relevant
chunk/document coverage, Recall@K, and omission reasons. It is deterministic and
accepts command-line overrides.

## Synthetic result

Python 3.13.5 run with default parameters:

| Policy | Selected docs | Relevant chunks | Relevant docs | Recall@8 |
|---|---:|---:|---:|---:|
| Current greedy | 3 | 6 / 20 | 3 | 0.30 |
| Round-robin document diversity | 8 | 8 / 20 | 8 | 0.40 |

Both policies fill all 8 chunk slots and the same 640-character budget. In this
constructed ordering, greedy selection spends slots on the first three recent
documents; round-robin spreads the first slot across eight documents. The
alternative improves fixture coverage by 10 percentage points, but it also
changes ranking priority and may demote multiple high-value passages from one
document. The result is a candidate-order sensitivity demonstration, not a
recommendation to replace the production policy.

## Interpretation and next gate

The result motivates an owner-approved relevance evaluation specifically for
context packing, separate from retrieval ranking. A useful evaluation set should
include queries whose relevant passages are concentrated in one document and
queries whose evidence is distributed across many documents; graded relevance,
contradictory sources, source freshness, document length, and mixed Ukrainian /
English content should be represented. Compare policies on the identical
50-candidate window and report Recall@K, nDCG@K, unique-source coverage,
character/token budget use, latency, and omitted-source reasons.

Any alternative must preserve the existing workspace/authorship predicates,
source IDs, document/chunk hashes, offsets, and post-generation citation
verification. The synthetic probe models none of those invariants and cannot
justify a production change.

## Limits

- Synthetic fixture only; labels are hand-authored.
- No repository database, actual documents, retrieval query, SQLite candidate
  scan, workspace ACL/authorship filtering, model provider, or answer generation.
- No latency, memory, tokenization, multilingual, adversarial, or production
  distribution measurement.
- The round-robin policy is a comparison baseline, not an implementation proposal.
- No production runtime, tests, API, schema, dependencies, auth/ACL, CI workflows,
  or user data changed.

Research only. No production adoption or readiness claim is made.
