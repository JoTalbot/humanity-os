# Reasoning Engine lookup microbenchmark — 2026-12-22

## Scope and method

This measures two isolated kernels from `docs/RESEARCH_REASONING_SCALING.md`: R1, repeated linear search for a `depends_on` relation by ordered claim-ID pair versus a request-local dictionary; and R2, repeated SQLite lookups for missing neighbor claims versus a request-local cache storing hits and misses.

Run: `python benchmarks/benchmark_reasoning_lookup_prototypes.py --iterations 30`.

The script uses deterministic synthetic fixtures, five warm-up calls, 30 timed iterations, median/p95/max, and peak traced Python allocation. SQLite fixture setup is outside the timed region.

Environment: Python 3.13.5; SQLite 3.46.1; Linux x86_64/glibc 2.41; in-memory SQLite.

## Results — R1 dependency relation lookup

| Fixture | Relations | Baseline p50 | Indexed p50 | Baseline p95 | Indexed p95 |
|---|---:|---:|---:|---:|---:|
| tiny | 49 | 0.0192 ms | 0.0067 ms | 0.0223 ms | 0.0088 ms |
| typical | 629 | 0.3276 ms | 0.0211 ms | 0.4132 ms | 0.0304 ms |
| dense | 5,049 | 4.0957 ms | 0.0950 ms | 5.0676 ms | 0.1569 ms |
| duplicate-neighbor | 5,049 | 4.3446 ms | 0.0958 ms | 5.2630 ms | 0.2230 ms |

The fixture deliberately puts non-dependency edges before dependency edges, a pessimistic lookup order. The index uses `setdefault` to preserve first-match behavior for duplicate ordered pairs. Outputs matched.

## Results — R2 missing-neighbor lookup

| Fixture | Edges | Unique missing IDs | Baseline SQL reads | Cached SQL reads | Baseline p50 | Cached p50 |
|---|---:|---:|---:|---:|---:|
| tiny | 40 | 4 | 40 | 4 | 0.0888 ms | 0.0150 ms |
| typical | 600 | 20 | 600 | 20 | 1.3799 ms | 0.1081 ms |
| dense | 5,000 | 100 | 5,000 | 100 | 13.7166 ms | 1.9847 ms |
| duplicate-neighbor | 5,000 | 5 | 5,000 | 5 | 13.0897 ms | 1.5852 ms |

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