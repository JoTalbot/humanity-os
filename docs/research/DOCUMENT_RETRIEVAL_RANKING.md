# Research: document retrieval relevance and ranking baseline

## Question

Does the current lexical retrieval contract provide a useful ranked top-k context, and what would a relevance-aware baseline change?

## Source observation

At the inspected `main` revision, `DocumentsStore.search()` tokenizes the query with the same case-folded 2+ character word/hyphen expression used by the prototype, caps the query at 12 terms, and requires every term to occur as a substring of a chunk. Matching chunks are returned in document creation-time order, then chunk ordinal order. `prepare_context()` examines at most 50 search results and selects up to the requested passage limit (default 5). There is no relevance score or rank evaluation in this path.

This is a source-level behavior description, not a claim that all user queries are harmed by it.

## Probe

Run:

```sh
python benchmarks/probe_document_retrieval_ranking.py
```

The standard-library-only probe creates 96 deterministic synthetic chunks across six topics, with four manually graded relevant chunks per query and twelve newer distractors per topic. It compares:

1. Current-style all-query-terms substring matching with recency ordering.
2. A small BM25 ranking prototype that admits chunks containing any query term and ranks them by term frequency, inverse document frequency, and length normalization.

It reports per-query and macro Recall@5, MRR@5, and nDCG@5. The relevance grades are fixture labels, not model judgments.

## Observations

Python 3.13 synthetic run:

| Retriever | Recall@5 | MRR@5 | nDCG@5 |
|---|---:|---:|---:|
| Current-style all-terms + recency | 0.000 | 0.000 | 0.000 |
| BM25 prototype | 0.958 | 1.000 | 0.968 |

The all-terms baseline returned no candidate for these multi-concept queries because each relevant chunk covered only part of the query. BM25 recovered relevant chunks in this constructed fixture; one query still had incomplete top-five recall and some cross-topic candidates.

## Interpretation and limitations

- The fixture deliberately stresses long multi-concept queries and recency ordering. It is not representative sampling of real user queries.
- Relevance labels are hand-authored, and the corpus is small, synthetic, English-only, and generated from known topic templates.
- The probe does not use the repository database, actual chunking, workspace ACL/authorship filters, production document distribution, SQLite query costs, concurrency, or end-to-end answer quality.
- BM25 is a ranking baseline, not a production recommendation. Tokenization, phrase semantics, Unicode casefold behavior, query expansion, short queries, common terms, and adversarial keyword stuffing need broader evaluation.
- The current search function returns no more than 50 matches; the prototype scores the complete synthetic corpus. The candidate-window difference is intentional for this first diagnostic and must be controlled in a production comparison.
- No semantic retrieval, embeddings, reranker, external provider, or outbound processing is used.

## Suggested next evaluation gate

Before changing retrieval behavior, collect an owner-approved, privacy-safe query/chunk relevance set with graded judgments; include Ukrainian and English, exact identifiers, short/long queries, contradictory sources, and private/shared workspace cases. Evaluate Recall@k, MRR, nDCG, latency, candidate counts, and ACL invariants on the same candidate window. Preserve exact source IDs, hashes, offsets, and post-generation source verification. Any provider-backed reranking must remain separately opt-in with explicit data disclosure.

## Scope

Research only. No production retrieval, API, schema, tests, dependencies, authentication, workspace policy, or CI workflow changed. No production adoption or readiness claim is made.
