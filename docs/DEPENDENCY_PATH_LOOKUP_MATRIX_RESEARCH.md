# Research: dependency-path lookup workload matrix

## Question

Does replacing repeated linear scans of selected relations with a one-pass
`depends_on` pair index preserve behavior and reduce lookup cost across more
than the late-hit synthetic fixture in PR #998?

## Method

Run:

```bash
python benchmarks/benchmark_dependency_path_lookup_matrix.py --iterations 100
```

The standard-library-only probe compares the existing first-match linear
lookup with a one-pass dictionary keyed by
`(source_claim_id, target_claim_id)`. Index construction is included in each
timed indexed call. Before timing each scenario, the complete resolved
path/relation-ID output is asserted equal. Duplicate edges additionally assert
that the first relation ID wins.

The fixture uses 50 paths of five claims, with 4,800 unrelated edges (or
relation decoys) and five deliberately different distributions:

- **early-hit**: matching dependency edges precede unrelated edges.
- **late-hit**: matching dependency edges follow unrelated edges.
- **miss**: no matching dependency edges exist.
- **duplicate**: a second matching edge appears after the first, testing
  insertion-order/first-match semantics.
- **mixed-relation**: same-pair non-dependency decoys precede the actual
  `depends_on` edges; other unrelated edges mix `depends_on`, `supports`,
  and `contradicts`.

Percentiles use nearest-rank (`ceil(p*n)`, 1-based), avoiding the prior
indexing behavior that could under-rank p95 for small sample counts. p50 is
the median; p95 and p99 use nearest-rank.

## Observed synthetic run

Environment: Python 3.13.5, Linux x86_64, 100 measured iterations per method
and scenario, five warm-up calls. One run produced:

| Scenario | Linear p50 / p95 / p99 (ms) | Indexed p50 / p95 / p99 (ms) | p50 speedup |
| --- | ---: | ---: | ---: |
| early-hit | 0.707 / 0.994 / 1.106 | 0.242 / 0.383 / 0.492 | 2.9x |
| late-hit | 26.195 / 34.851 / 38.018 | 0.250 / 0.453 / 0.481 | 104.6x |
| miss | 6.256 / 8.396 / 9.674 | 0.218 / 0.418 / 1.365 | 28.7x |
| duplicate | 0.797 / 1.334 / 2.791 | 0.289 / 0.572 / 0.744 | 2.8x |
| mixed-relation | 29.898 / 39.109 / 53.310 | 0.256 / 0.420 / 0.635 | 116.9x |

All five scenarios passed exact output equivalence. The duplicate scenario
confirmed that the index returns the same first edge as the linear scan.
Early-hit and duplicate-heavy cases show much smaller gains than late-hit and
mixed-relation cases; the result is workload-position sensitive, not a
universal speedup.

## Interpretation and recommendation

The data supports the algorithmic hypothesis that a one-pass index can reduce
repeated relation scans, including misses. It does not justify a production
runtime change by itself. This remains a synthetic microbenchmark: it does not
model real graph degree distributions, selected-relation construction,
database access, Pydantic serialization, report persistence, concurrent
requests, or end-to-end request latency. Timing is host- and load-sensitive;
the p95/p99 values are especially noisy at this sample size.

Before a runtime patch, profile representative real selected-relation
distributions and confirm the index's memory cost and lifecycle. If adopted,
build the index once after relation selection and preserve
first-match `setdefault` behavior. Do not alter graph traversal, limits,
authorization, workspace predicates, or persisted report semantics.

## Evidence boundary

- The benchmark is a standalone Python standard-library probe.
- Exact output equivalence was checked for every scenario before timing.
- No production runtime change, repository pytest/Ruff run, or GitHub Actions
  success is claimed by this research.
- No production load test or SLO conclusion is claimed.
