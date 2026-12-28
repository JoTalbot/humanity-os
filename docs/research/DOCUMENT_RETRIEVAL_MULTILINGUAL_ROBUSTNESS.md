# Research: multilingual retrieval and keyword-stuffing robustness

## Question

Does the first synthetic BM25 ranking result survive a small Ukrainian/English fixture, and does term-frequency ranking remain robust when a non-relevant chunk repeats query terms?

## Source observation

At the inspected `main` implementation, `DocumentStore.search()` extracts up to 12 case-folded tokens with `[\\w-]{2,}`, requires every token to occur as a substring in a chunk, and returns matches in document-created-descending / chunk-ordinal order. It does not compute relevance scores. Workspace and authorship predicates are applied in SQL before the Python substring filter; this probe does not exercise those authorization predicates.

## Probe

Run:

```sh
python benchmarks/probe_document_retrieval_multilingual_robustness.py
```

The dependency-free fixture contains 75 synthetic chunks, seven English/Ukrainian queries, 42 graded relevant chunk IDs, newer partial-match distractors, and one deliberately keyword-stuffed non-relevant chunk per topic. It compares the current all-terms + recency behavior with a compact BM25 prototype. Metrics are macro Recall@5, MRR@5, and nDCG@5. A BM25 ablation removes the stuffed chunks to expose their influence.

## Observations

Equivalent local harness on Python 3.13 produced:

| Retriever | Recall@5 | MRR@5 | nDCG@5 |
|---|---:|---:|---:|
| Current all-terms + recency | 0.0000 | 0.0000 | 0.0000 |
| BM25 with stuffed chunks | 0.5000 | 0.7143 | 0.4723 |
| BM25 without stuffed chunks | 0.5000 | 1.0000 | 0.5461 |

The keyword-stuffed chunk ranked first for 4 of 7 queries in the BM25 run. Removing those synthetic chunks improved MRR and nDCG, but did not improve Recall@5. This is a useful counterexample to treating BM25 as a drop-in fix: it recovers partial-term relevant passages in this fixture, while term repetition can still distort rank.

## Interpretation and limitations

- This is a deliberately small synthetic diagnostic, not an estimate of real user relevance or a production benchmark.
- The Ukrainian/English examples are hand-authored fragments, not a representative multilingual corpus; the fixture does not test translation, morphology, stemming, transliteration, or mixed-language queries.
- Relevance labels are authored with the corpus. No user queries, private documents, production database, or model-generated judgments are used.
- The current implementation's SQL workspace/authorship filtering and its 50-result candidate limit are not executed by this synthetic probe. ACL equivalence and candidate-window parity remain mandatory before any production comparison.
- The BM25 implementation is intentionally small and has no stop-word handling, phrase semantics, field weighting, calibration, or robust anti-spam policy. The stuffing result is a warning, not a general claim about BM25 implementations.
- No latency, memory, concurrent load, answer correctness, citation support, or end-to-end retrieval quality is measured.

## Decision

Do not replace production retrieval or add BM25 dependencies based on this result. A next meaningful gate is an owner-approved, privacy-safe graded query/chunk set with bilingual and mixed-language examples, identifiers, short queries, keyword-stuffed distractors, and workspace-private cases. Compare retrievers over the exact same ACL-filtered candidate window and record Recall@k, MRR, nDCG, latency, candidate counts, and provenance preservation.

## Scope

Research only. No production runtime, tests, dependencies, API, schema, auth/ACL, or CI workflow changed. No external model/provider or outbound data processing is used. No production adoption or readiness claim is made.
