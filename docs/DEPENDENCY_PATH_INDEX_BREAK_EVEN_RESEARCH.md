# Research: dependency-path index break-even envelope

## Question

At what sampled relation-count / pair-probe combinations does building a
first-match `depends_on` index become faster than repeating the current
linear lookup, including the index construction cost?

## Method

Run:

```bash
python benchmarks/benchmark_dependency_path_index_breakeven.py --iterations 40
```

The standard-library probe sweeps candidate relation counts 100, 500, 1,500,
and 5,000 against 1, 2, 5, 10, 20, 50, 100, 150, and 250 pair probes. It
compares four distributions: early hit, late hit, miss, and duplicate edges.
The indexed timing includes building the map and resolving every query;
linear timing repeats the current first-match scan. Exact result equivalence
is asserted before timing, and duplicate scenarios assert first-match identity.

The candidate counts and probe counts are a deliberately sampled workload
grid. They are not inferred production distributions. The benchmark uses
lightweight dataclass edges, no SQLite, no Pydantic model construction, and no
application initialization.

## Observed sampled break-even points

Environment: Python 3.13.5, Linux x86_64; 40 measured iterations per
combination after five warmups. The first observed win is the smallest probe
count in the configured grid where build + lookup median is lower than the
linear scan median.

| Candidate relations | Early hit | Late hit | Miss | Duplicate |
|---:|---:|---:|---:|---:|
| 100 | 20 probes | 2 probes* | 2 probes* | 20 probes |
| 500 | 50 probes | 5 probes | 5 probes | 50 probes |
| 1,500 | 100 probes | 5 probes | 5 probes | 100 probes |
| 5,000 | 150 probes | 5 probes | 5 probes | 150 probes |

Representative p50 observations (milliseconds):

| Candidates | Probes | Scenario | Linear scan | Build + indexed lookup |
|---:|---:|---|---:|---:|
| 100 | 10 | early hit | 0.0024 | 0.0046 |
| 500 | 50 | early hit | 0.0365 | 0.0224 |
| 1,500 | 50 | early hit | 0.0386 | 0.0574 |
| 5,000 | 50 | early hit | 0.0384 | 0.1837 |
| 5,000 | 5 | late hit | 0.4312 | 0.1795 |
| 5,000 | 5 | miss | 0.4535 | 0.2598 |

At 100 candidates / 2 probes, the late-hit and miss p50 differences were only about 0.00005–0.00029 ms, close to the measurement noise floor; treat 5 probes as the conservative observed break-even for those small samples.\n\n*The first observed 2-probe win at 100 candidates is marginal and not a stable threshold.\n\nThe sampled-grid threshold is workload-position sensitive. Early-hit and
duplicate workloads can favor scanning even at large candidate counts when
the number of probes is small. Late-hit and miss workloads amortize index
construction much sooner because each linear lookup traverses most or all of
the candidate list.

## Interpretation and recommendation

- Do not encode a universal threshold from this table. The break-even point
  changes with edge order, probe count, relation distribution, Python/runtime
  version, and object representation.
- The measurements strengthen the case for benchmarking representative
  selected-relation/path-pair distributions before a runtime change.
- If a runtime index is later proposed, compare a hybrid strategy against the
  exact production-shaped fixture and preserve first-match behavior with
  insertion-order `setdefault`.
- No graph traversal, relation selection, API/schema, authorization,
  workspace predicate, persistence, WAL, or request-limit change is justified
  by this synthetic probe.

## Evidence boundary

- The committed probe asserts exact output equivalence for every sampled
  combination and explicitly verifies duplicate first-match identity.
- Timings are host-sensitive synthetic microbenchmarks, not production
  latency, throughput, memory, or SLO evidence.
- This run was executed in an isolated Python 3.13.5/Linux analysis runtime.
  Repository pytest, Ruff, and exact-head GitHub Actions have not been run or
  claimed in this research batch. The stacked PR base is an `agent-5/*` branch,
  which is not included in the current workflow's `pull_request.branches`
  base-branch filter; an automatic PR CI run is therefore not expected.
