# Research: dependency-index amortization

## Question

When does a one-pass `depends_on` pair index repay its construction cost, and
how does reuse across repeated path queries change the break-even point?

## Method

Run from the repository root:

```bash
python benchmarks/benchmark_dependency_path_index_amortization.py --iterations 30
```

The standalone probe sweeps edge counts (default 1,000 and 5,000), path counts
(1, 10, 50), and repeated-query counts (1, 8, 32). It compares three complete
request batches:

1. repeated linear scans, rebuilding nothing;
2. build the pair index once, then reuse it for every path-query batch;
3. rebuild the pair index before each query batch.

The fixture deliberately places matching dependency edges after unrelated
edges. Each case checks exact resolved path/relation-ID equality before timing.
The index uses `setdefault`, preserving first-match behavior. p50 is the
median; p95 uses nearest-rank. Index construction is included in both indexed
measurements, so the once/reuse comparison does not hide setup cost.

## Interpretation boundary

This is a synthetic algorithm experiment, not a production benchmark. It does
not model database reads, relation selection, real graph-degree distributions,
serialization, report persistence, concurrent requests, or application-level
index lifecycle. Its late-hit fixture intentionally favors indexed lookup.
Use results to identify candidate break-even regions, not to claim universal
speedups or SLO improvements.

A runtime change would still require profiling representative
`ReasoningEngine.run()` workloads, measuring index memory/lifetime, confirming
that selected relations are stable for the full reuse interval, and preserving
first-match semantics. Do not change graph traversal, authorization,
workspace predicates, API/schema, or persisted report semantics based on this
probe alone.

## Evidence boundary

- The script uses only the Python standard library and synthetic in-memory data.
- Exact output equivalence is asserted before each timed case.
- No production runtime change or production latency claim is made.
- Repository pytest, Ruff, and exact-head Actions are not claimed by this
  research note; CI must validate the PR head.


## Follow-up execution — 2026-12-22 16:47 UTC

A bounded subset of the committed benchmark logic was executed in Python 3.13.5 (Linux runtime), with 30 timed iterations per case after warm-up. All cases ran the benchmark's exact-output assertion before timing. Results are milliseconds, p50 / nearest-rank p95:

| Edges | Paths | Requests | Linear | Build once + reuse | Rebuild/request |
|---:|---:|---:|---:|---:|---:|
| 1,000 | 1 | 1 | 0.112 / 0.811 | 0.049 / 0.090 | 0.045 / 0.127 |
| 1,000 | 10 | 8 | 9.882 / 12.206 | 0.141 / 0.191 | 0.498 / 1.425 |
| 5,000 | 1 | 1 | 0.573 / 0.897 | 0.262 / 0.470 | 0.232 / 0.399 |
| 5,000 | 10 | 8 | 47.334 / 57.537 | 0.302 / 0.460 | 2.148 / 3.540 |
| 5,000 | 50 | 1 | 34.666 / 40.774 | 0.307 / 0.449 | 0.345 / 0.454 |
| 5,000 | 50 | 8 | 255.777 / 306.376 | 0.610 / 0.847 | 2.622 / 4.935 |

Interpretation: under this deliberately late-hit in-memory fixture, one-time index construction plus reuse beats repeated scans in all six selected cases; rebuilding per request is substantially more expensive than reuse at 8 requests. At 1 request and 50 paths, build-once is approximately tied with rebuilding per request, as expected because both pay one index build. The tiny 1,000-edge / 1-path case shows small absolute differences and noisy p95; it does not establish a universal break-even point.

Execution boundary: the full default 18-case CLI matrix exceeded the 60-second execution window before completion. The reported six-case subset was run with 30 iterations per case using the benchmark's fetched implementation logic; it is not a run of the full repository test suite. The benchmark is synthetic and omits SQLite, production graph distributions, relation-selection reads, serialization, and persistence. No production latency/SLO or end-to-end ReasoningEngine improvement is claimed. Repository pytest, Ruff, and exact-head GitHub Actions remain unverified.
