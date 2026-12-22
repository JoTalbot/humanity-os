# Reasoning Engine lookup microbenchmark — 2026-12-22

## Scope and method

This measures two isolated kernels from `docs/RESEARCH_REASONING_SCALING.md`: R1, repeated linear search for a `depends_on` relation by ordered claim-ID pair versus a request-local dictionary; and R2, repeated SQLite lookups for neighbors versus a request-local cache storing both hits and misses.

Run: `python benchmarks/benchmark_reasoning_lookup_prototypes.py --iterations 30`.

The script uses deterministic synthetic fixtures, five warm-up calls, 30 timed iterations, median/nearest-rank p95/max, and peak traced Python allocation. SQLite fixture setup is outside the timed region. The p95 index uses nearest-rank (`ceil(0.95 * n)`), including for small sample counts.

Environment: Python 3.13.5; SQLite 3.46.1; Linux x86_64/glibc 2.41; in-memory SQLite.

## Results — R1 dependency relation lookup

| Fixture | Relations | Duplicate ordered pairs | Baseline p50 | Indexed p50 | Baseline p95 | Indexed p95 |
|---|---:|---:|---:|---:|---:|---:|
| tiny | 49 | 0 | 0.0190 ms | 0.0067 ms | 0.0464 ms | 0.0085 ms |
| typical-duplicate-pairs | 637 | 8 | 0.3385 ms | 0.0223 ms | 0.6452 ms | 0.0830 ms |
| dense-mixed-duplicates | 5,074 | 25 | 4.3294 ms | 0.0980 ms | 5.7203 ms | 0.1529 ms |
| duplicate-neighbor | 5,074 | 25 | 4.5253 ms | 0.0980 ms | 5.3637 ms | 0.2139 ms |

The fixture deliberately puts non-dependency edges before dependency edges. Duplicate `depends_on` pairs are appended after their originals; the index uses `setdefault` and the harness asserts that the first relation ID is preserved. Baseline and indexed path outputs matched.

## Results — R2 neighbor lookup

| Fixture | Edges | Positive rows | Negative rows | Baseline SQL reads | Cached SQL reads | Baseline p50 | Cached p50 |
|---|---:|---:|---:|---:|---:|---:|---:|
| tiny (miss-only) | 40 | 0 | 40 | 40 | 4 | 0.0967 ms | 0.0149 ms |
| typical (miss-only) | 600 | 0 | 600 | 600 | 20 | 1.5153 ms | 0.1178 ms |
| dense mixed | 5,000 | 2,500 | 2,500 | 5,000 | 100 | 16.7602 ms | 2.1658 ms |
| duplicate-neighbor mixed | 5,000 | 2,500 | 2,500 | 5,000 | 55 | 16.4266 ms | 1.7612 ms |

Baseline and cached `(source, payload-or-None)` sequences matched in every fixture. The cache stores positive payloads and explicit `None` misses; SQL reads fall to the number of distinct target IDs (including both positive and negative targets).

## Interpretation and limits

The added fixtures close two synthetic coverage gaps: duplicate dependency-pair first-match semantics and mixed positive/negative neighbor-cache behavior. The nearest-rank p95 calculation also avoids the previous off-by-one/rounding ambiguity for small sample counts.

These results support prioritizing R1/R2 for a production-shaped experiment, but are not end-to-end `ReasoningEngine` results. The deliberately lookup-heavy fixtures, in-memory SQLite, and lack of concurrent writers mean absolute timings must not be extrapolated to production. The benchmark does not exercise production stores, workspace authorization predicates, evidence/independence analysis, persistence, or complete `ReasoningRun` output.

## Next gate

- Compare complete normalized `ReasoningRun` output and persisted payload.
- Preserve the first matching `depends_on` edge for duplicate ordered pairs.
- Keep all caches local to one `run()`; never use process-global caching.
- Prove workspace/principal isolation with adversarial fixtures and unchanged arguments on first lookups.
- Exercise concurrent graph mutation and real-store query counts.
- Measure typical and dense workloads against production store adapters.

**Conclusion:** the expanded microbenchmark improves semantic coverage and supports the next experiment; it does not justify a production runtime optimization.
