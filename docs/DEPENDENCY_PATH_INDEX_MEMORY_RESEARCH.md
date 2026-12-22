# Research: dependency-path index memory envelope

## Question

What additional Python allocation is retained when building the proposed
first-match `depends_on` pair index, and how does duplicate-pair density affect
that cost?

This complements the latency break-even study: an index may reduce repeated
scans but has a per-request memory cost and transient allocation peak.

## Method

Run:

```bash
python benchmarks/benchmark_dependency_path_index_memory.py --iterations 9
```

The standard-library probe creates 100 through 50,000 synthetic relation
objects, with 75% of rows marked `depends_on`. It sweeps 0%, 50%, and 90%
duplicate dependency-pair rates. The index uses the same insertion-order
`setdefault` behavior as the latency probe. `tracemalloc` starts after the
edge fixture is allocated, so the measurements isolate index construction
rather than counting the existing relation objects. Both retained allocation
and peak allocation during construction are reported.

Before allocation reporting, up to 32 dependency rows (first and last 16) are
checked against a linear first-match lookup. This bounded check validates
insertion-order duplicate identity without turning the largest fixture into a
quadratic validation run.

## Observed measurements

Environment: Python 3.13.5, Linux x86_64; 9 repetitions, median retained and
peak traced allocations. Representative output:

| Relation rows | Duplicate pairs | Index entries | Retained bytes | Peak bytes |
|---:|---:|---:|---:|---:|
| 100 | 0% | 75 | 6,464 | 6,512 |
| 500 | 0% | 375 | 39,456 | 46,896 |
| 1,500 | 0% | 1,125 | 99,896 | 99,944 |
| 5,000 | 0% | 3,750 | 357,488 | 374,216 |
| 20,000 | 0% | 15,000 | 1,429,912 | 1,496,576 |
| 50,000 | 0% | 37,500 | 3,410,800 | 3,410,848 |
| 50,000 | 50% | 18,750 | 1,639,968 | 1,640,016 |
| 50,000 | 90% | 3,750 | 357,600 | 374,272 |

The full duplicate-rate sweep is reproducible with the committed script; the
table is a selected sample, not a universal bytes-per-edge constant.

## Interpretation

- Index memory scales with the number of unique dependency pairs, not simply
  the total relation count. Duplicate-heavy fixtures retain fewer dictionary
  entries, though they still incur temporary tuple allocation while building.
- Peak allocation can exceed retained allocation during construction. A
  request handling many large graphs concurrently could multiply this cost.
- The measurement excludes application objects, SQLite page/cache memory,
  allocator fragmentation, concurrent request overhead, and process RSS.
- The non-monotonic small-sample retained values reflect Python allocator and
  tracing behavior; do not fit a linear capacity formula from these points.

## Recommendation

Treat memory as a separate adoption gate alongside the latency envelope.
Before adding a runtime index, measure representative production-shaped
selected relation sets, concurrent request counts, and process RSS under load.
Do not derive a hard runtime threshold or alter production behavior from this
synthetic probe alone.

## Evidence boundary

- Python 3.13.5/Linux synthetic fixture; no production database or app startup.
- A bounded first/last sample of up to 32 dependency rows is checked against the linear first-match implementation.
- No pytest, Ruff, application integration, load test, or exact-head CI result
  is claimed by this research note.
