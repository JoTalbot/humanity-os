# Reasoning comparison: structured-claim coverage bound

## Question

What is the bounded work envelope of the structured-claim coverage-gap stage in
`ReasoningEngine.compare()`, and does its current set-difference implementation
remain equivalent to a straightforward reference implementation at the request
limits?

## Source-grounded bounds

The current request model permits 2–10 alternative roots and at most 50 selected
claims per reasoning run. Therefore, the coverage stage receives at most 500
claim occurrences before deduplication. It normalizes each complete structured
claim into a six-part key (subject, predicate, object, scope, modality, temporal
label), forms the union of proposition keys, then visits sorted missing keys for
each target alternative. The output is capped at 500 gaps.

A proposition key can occur in several alternatives; the current code preserves
peer claim IDs in the result. The stage is descriptive only and must not be
interpreted as a missing-real-world-evidence detector or hypothesis score.

## Prototype

`benchmarks/benchmark_reasoning_compare_coverage_bound.py` mirrors the current
set-union / per-target set-difference / sorted-output shape. A deliberately
straightforward oracle scans every union key for every target and builds the same
peer references. Every timed result is checked for exact equality with the
oracle before it is reported.

The default matrix uses 10 alternatives × 50 claims and three overlap densities:
0%, 50%, and 90%. It performs five warm-up runs and 30 measured iterations per
case. The benchmark reports p50, nearest-rank p95, maximum time, unique
proposition count, and returned gap count.

## Interpretation and adoption

This harness is a bounded Python algorithm microbenchmark, not a production
ReasoningEngine, SQLite, API, concurrent-load, or end-to-end comparison benchmark.
Synthetic claim keys intentionally omit Pydantic model construction and store
reads. Host-specific timings must not become an SLO or runtime threshold.

The current limits make the operation small and bounded; this experiment is
intended to preserve a reproducible baseline rather than justify an optimization.
No runtime change is recommended unless representative production-shaped
measurements show a material bottleneck while retaining exact output semantics.

## Reproduction

```sh
python benchmarks/benchmark_reasoning_compare_coverage_bound.py
python benchmarks/benchmark_reasoning_compare_coverage_bound.py --alternatives 10 --claims 50 --warmups 5 --iterations 30
```

## Evidence boundary

- Standard-library-only synthetic fixture.
- Exact output equivalence is asserted against the reference oracle.
- Timings describe only this Python stage and this host.
- No repository pytest, Ruff, production load, SQLite, or exact-head GitHub Actions
  result is implied by running this script.


## Initial synthetic measurements

Executed the benchmark-equivalent harness on Python 3.13.5 / Linux x86_64 with
10 alternatives × 50 claims, five warm-ups, and 30 measured iterations per case.
All timed outputs matched the reference oracle exactly.

| Shared proposition ratio | Unique propositions | Returned gaps | p50 | nearest-rank p95 |
|---:|---:|---:|---:|---:|
| 0% | 500 | 500 (cap reached) | 1.171 ms | 2.388 ms |
| 50% | 275 | 500 (cap reached) | 1.099 ms | 1.557 ms |
| 90% | 95 | 450 | 0.856 ms | 1.262 ms |

These measurements are preliminary host-specific observations. The 500-gap
cap affects the reported output in the first two cases; the numbers do not
include request validation, Pydantic construction, store reads, SQLite, or
serialization. They do not establish an application latency budget.
