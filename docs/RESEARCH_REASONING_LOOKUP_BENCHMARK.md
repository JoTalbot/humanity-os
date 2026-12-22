# Reasoning Engine lookup microbenchmark — 2026-12-22

## Scope and method

This measures two isolated kernels from `docs/RESEARCH_REASONING_SCALING.md`: R1, repeated linear search for a `depends_on` relation by ordered claim-ID pair versus a request-local dictionary; and R2, repeated SQLite lookups for missing neighbor claims versus a request-local cache storing hits and misses.

Run: `python benchmarks/benchmark_reasoning_lookup_prototypes.py --iterations 30`.

The script uses deterministic synthetic fixtures, five warm-up calls, 30 timed iterations, median/p95/max, and peak traced Python allocation. SQLite fixture setup is outside the timed region.

Environment: Python 3.13.5; SQLite 3.46.1; Linux x86_64/glibc 2.41; in-memory SQLite.

## Results — R1 dependency relation lookup

| Fixture | Relations | Baseline p50 | Indexed p50 | Baseline p95 | Indexed p95 |
|---|---:|---:|---:|---:|---:|
| tiny | 49 | 0.0187 ms | 0.0066 ms | 0.0281 ms | 0.0083 ms |
| typical | 629 | 0.3234 ms | 0.0212 ms | 0.5310 ms | 0.0240 ms |
| dense | 5,049 | 4.2189 ms | 0.0951 ms | 4.9874 ms | 0.1272 ms |
| duplicate-neighbor | 5,049 | 4.1215 ms | 0.0948 ms | 4.5174 ms | 0.1213 ms |

The fixture deliberately puts non-dependency edges before dependency edges, a pessimistic lookup order. The index uses `setdefault` to preserve first-match behavior for duplicate ordered pairs. Outputs matched.

## Results — R2 missing-neighbor lookup

| Fixture | Edges | Unique missing IDs | Baseline SQL reads | Cached SQL reads | Baseline p50 | Cached p50 |
|---|---:|---:|---:|---:|---:|
| tiny | 40 | 4 | 40 | 4 | 0.0878 ms | 0.0147 ms |
| typical | 600 | 20 | 600 | 20 | 1.4369 ms | 0.1081 ms |
| dense | 5,000 | 100 | 5,000 | 100 | 13.2306 ms | 1.8862 ms |
| duplicate-neighbor | 5,000 | 5 | 5,000 | 5 | 13.3204 ms | 1.5509 ms |

All `(source, payload-or-None)` sequences matched. Explicit cached `None` values prevent repeated queries for missing rows.

## Interpretation and limits

These results support prioritizing R1/R2 for a production-shaped experiment, but are not end-to-end `ReasoningEngine` results. The deliberately lookup-heavy fixtures, in-memory SQLite, and lack of concurrent writers mean absolute timings must not be extrapolated to production. The benchmark does not exercise production stores, workspace authorization predicates, evidence/independence analysis, persistence, or complete `ReasoningRun` output.

## Next gate

- Compare complete normalized `ReasoningRun` output and persisted payload.
- Preserve the first matching `depends_on` edge for duplicate ordered pairs.
- Keep all caches local to one `run()`; never use process-global caching.
- Prove workspace/principal isolation with adversarial fixtures and unchanged arguments on first lookups.
- Exercise concurrent graph mutation and real-store query counts.
- Measure typical and dense workloads against production store adapters.

**Conclusion:** microbenchmark evidence justifies the next experiment, not a production runtime optimization.