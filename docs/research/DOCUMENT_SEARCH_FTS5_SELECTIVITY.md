# FTS5 selectivity envelope for substring search

Date: 2026-12-23  
Status: research-only benchmark; no production index recommendation.

## Question

How does a trigram FTS5 candidate index behave when the searched substring is common rather than selective? The canonical-casefold prototype established promising results for a small deterministic corpus, but an index can still return most rows for high-frequency trigrams. This probe measures that candidate-density effect and compares it with the reference substring scan.

## Method

`benchmarks/probe_document_search_fts5_selectivity.py` builds an in-memory SQLite database with 3,000, 12,000, and 30,000 deterministic synthetic rows. It creates an external-content FTS5 trigram index over Python-casefolded text, then compares ordered result IDs and latency for:

- `needle`: approximately 1% prevalence;
- `alpha`: approximately 25% prevalence;
- `the`: approximately 75% prevalence.

Each timing includes query execution, ordered row retrieval, and the Python substring post-filter. It reports candidate rows, final hits, p50/p95, and the indexed-to-scan p50 ratio. The benchmark uses one fixed seed and seven repeats by default.

## Observations

On Python 3.13.5 / SQLite 3.46.1, one local execution produced:

| Rows | Query prevalence | Scan p50 | FTS p50 | FTS / scan |
|---:|---:|---:|---:|---:|
| 3,000 | `needle` ~1% | 2.487 ms | 0.161 ms | 0.06× |
| 3,000 | `alpha` ~25% | 3.198 ms | 1.363 ms | 0.43× |
| 3,000 | `the` ~75% | 1.890 ms | 1.601 ms | 0.85× |
| 12,000 | `needle` ~1% | 9.728 ms | 0.427 ms | 0.04× |
| 12,000 | `alpha` ~25% | 9.575 ms | 3.710 ms | 0.39× |
| 12,000 | `the` ~75% | 11.365 ms | 9.342 ms | 0.82× |
| 30,000 | `needle` ~1% | 29.331 ms | 0.829 ms | 0.03× |
| 30,000 | `alpha` ~25% | 31.827 ms | 11.403 ms | 0.36× |
| 30,000 | `the` ~75% | 40.183 ms | 30.603 ms | 0.76× |

All ordered IDs matched in the observed runs. For the 12,000-row fixture, candidate counts were 130 (`needle`), 2,969 (`alpha`), and 8,978 (`the`). The common-term query approached scan cost despite using FTS; candidate selectivity, not just corpus size, materially affects the result.

These numbers are a recorded local run, not portable performance expectations. In-memory SQLite, synthetic text lengths, one process, and warm-cache effects make them unsuitable as production forecasts.

## Research conclusion

FTS5 is not uniformly faster. A future production design should measure query-term candidate density and benchmark representative corpus distributions. A selective-term fast path may be valuable, while a high-frequency-term path may need a scan fallback or another plan. Do not introduce a threshold from this synthetic dataset: calibrate it against real, privacy-safe workload characteristics and the actual file-backed schema first.

## Adoption gates

Before production consideration:

- run repeated independent trials on file-backed databases with realistic chunk lengths and term-frequency distributions;
- include storage/index write amplification, WAL/checkpoint behavior, and concurrent readers/writers;
- compare query plans and timings with actual workspace predicates and authorship filters;
- ensure any adaptive plan preserves exact ordered results, post-filter semantics, result caps, and fail-closed workspace authorization;
- evaluate multi-term conjunctions and short-term scan fallback, not only single-term examples.

No production runtime, schema, API, dependencies, authorization, workspace policy, or CI workflow was changed.
