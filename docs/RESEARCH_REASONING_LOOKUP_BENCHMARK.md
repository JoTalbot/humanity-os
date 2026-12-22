# Reasoning Engine lookup microbenchmark — 2026-12-22

## Scope and method

This measures two isolated kernels from `docs/RESEARCH_REASONING_SCALING.md`: R1, repeated linear search for a `depends_on` relation by ordered claim-ID pair versus a request-local dictionary; and R2, repeated SQLite lookups for missing neighbor claims versus a request-local cache storing hits and misses.

Run from repository root: `python benchmarks/benchmark_reasoning_lookup_prototypes.py --iterations 30`.

The script uses deterministic synthetic fixtures, five warm-up calls, 30 timed iterations, median/p95/max, and asserts baseline/prototype output equality. SQLite fixture setup is outside the timed region.

Environment: Python 3.13.5; SQLite 3.46.1; Linux x86_64/glibc 2.41; in-memory SQLite.

## Results

### R1 — dependency relation lookup

| Fixture | Relations | Baseline p50 | Indexed p50 | Baseline p95 | Indexed p95 |
|---|---:|---:|---:|---:|---:|
| tiny (10 nodes, fanout 4) | 49 | 0.0248 ms | 0.0074 ms | 0.0270 ms | 0.0080 ms |
| typical (30 nodes, fanout 20) | 629 | 0.4715 ms | 0.0268 ms | 0.6010 ms | 0.0491 ms |
| dense (50 nodes, fanout 100) | 5,049 | 6.1828 ms | 0.1346 ms | 7.1021 ms | 0.1546 ms |
| duplicate-neighbor (50 nodes, fanout 100) | 5,049 | 6.2044 ms | 0.1350 ms | 8.5355 ms | 0.1535 ms |

The fixture deliberately puts non-dependency edges before dependency edges, a pessimistic lookup order. The index uses `setdefault` to preserve first-match behavior for duplicate ordered pairs. Outputs matched.

### R2 — missing-neighbor lookup

| Fixture | Edges | Unique missing IDs | Baseline SQL reads | Cached SQL reads | Baseline p50 | Cached p50 |
|---|---:|---:|---:|---:|---:|---:|
| tiny | 40 | 4 | 40 | 4 | 0.0922 ms | 0.0150 ms |
| typical | 600 | 20 | 600 | 20 | 1.5091 ms | 0.1120 ms |
| dense | 5,000 | 100 | 5,000 | 100 | 14.9880 ms | 1.8483 ms |
| duplicate-neighbor | 5,000 | 5 | 5,000 | 5 | 14.7865 ms | 1.5203 ms |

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