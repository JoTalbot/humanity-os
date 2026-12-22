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
