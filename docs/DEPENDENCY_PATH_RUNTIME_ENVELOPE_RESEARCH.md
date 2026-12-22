# Research: dependency-path lookup bounded runtime envelope

## Question

Does a one-pass `depends_on` pair index remain worthwhile when build cost and retained memory are included, at relation/path counts bounded by current `ReasoningEngine` request limits?

## Production bounds inspected

Source inspection of `src/humanity_os/reasoning.py` and `src/humanity_os/claim_graph.py` establishes:
- `ReasoningQuery.max_nodes` is capped at 50.
- Each visited claim neighborhood is bounded to 100 directly linked relations; the reasoning result records a limitation when that bound is reached.
- A conservative pre-deduplication envelope is up to 50 × 100 = 5,000 selected relation candidates. `selected_relations` is keyed by relation ID, so overlap can reduce retained count.
- The current resolver scans `selected_relations.values()` for every path pair.
- Path depth is capped at 5. The benchmark uses up to 250 pair probes as a bounded stress workload, not as a measured production path count.

This is a source-derived upper envelope, not a claim that ordinary requests select 5,000 distinct relations.

## Method

Run: `python benchmarks/benchmark_dependency_path_runtime_envelope.py --iterations 50`.

The standard-library probe compares linear first-match lookup, one-pass index construction (`setdefault` preserves first-match semantics), indexed lookups, and combined build + lookup time. It spans 100, 500, 1,500 and 5,000 relation candidates with 10, 50, 150 and 250 pair probes; scenarios are early hit, late hit, miss, and duplicate. Exact relation-ID output equivalence is asserted before timing.

Memory is measured with `tracemalloc` for the retained index allocation. The fixture uses a slotted dataclass rather than production Pydantic `ClaimRelation` objects; figures isolate additional dictionary/index cost and are not total application RSS.

## Observed run

Environment: Python 3.13.5, Linux x86_64, 50 measured iterations per operation, five warmups. Times are milliseconds; p50 is median and p95/p99 use nearest-rank.

| Candidates | Probes | Scenario | Linear p50 | Build p50 | Indexed lookup p50 | Build + lookup p50 | Index bytes |
|---:|---:|---|---:|---:|---:|---:|---:|
| 100 | 10 | early-hit | 0.0038 | 0.0041 | 0.0005 | 0.0046 | 1,104 |
| 100 | 10 | late-hit | 0.0222 | 0.0041 | 0.0005 | 0.0047 | 1,104 |
| 100 | 10 | miss | 0.0233 | 0.0041 | 0.0004 | 0.0046 | 1,104 |
| 110 | 10 | duplicate | 0.0037 | 0.0049 | 0.0005 | 0.0054 | 1,104 |
| 500 | 50 | early-hit | 0.0487 | 0.0205 | 0.0020 | 0.0226 | 9,240 |
| 500 | 50 | late-hit | 0.5451 | 0.0203 | 0.0021 | 0.0224 | 9,240 |
| 500 | 50 | miss | 0.6051 | 0.0208 | 0.0015 | 0.0223 | 9,240 |
| 550 | 50 | duplicate | 0.0485 | 0.0239 | 0.0020 | 0.0259 | 9,240 |
| 1,500 | 150 | early-hit | 0.4090 | 0.0616 | 0.0060 | 0.0676 | 18,448 |
| 1,500 | 150 | late-hit | 5.0588 | 0.0601 | 0.0063 | 0.0664 | 18,448 |
| 1,500 | 150 | miss | 5.5167 | 0.0608 | 0.0043 | 0.0651 | 18,448 |
| 1,650 | 150 | duplicate | 0.4010 | 0.0712 | 0.0056 | 0.0768 | 18,448 |
| 5,000 | 250 | early-hit | 1.1296 | 0.1996 | 0.0095 | 0.2091 | 73,744 |
| 5,000 | 250 | late-hit | 27.8697 | 0.1984 | 0.0101 | 0.2085 | 73,744 |
| 5,000 | 250 | miss | 30.5392 | 0.1992 | 0.0070 | 0.2063 | 73,744 |
| 5,250 | 250 | duplicate | 1.1752 | 0.2448 | 0.0098 | 0.2546 | 73,744 |

Duplicate fixtures add a second copy of each target edge, so candidate count is slightly above nominal size. Index entries remain unique and preserve the first edge.

## Interpretation

- At 100 candidates / 10 probes, index construction costs more than early-hit and duplicate-heavy linear scans; it remains faster for late hits and misses.
- At 500 candidates / 50 probes, build-inclusive p50 is faster in all four tested distributions (about 1.9×–27×).
- At 5,000 candidates / 250 probes, build-inclusive p50 is about 4.6× faster for duplicate-heavy/early-hit and about 134×–148× faster for late-hit/miss.
- The measured index retained 73,744 traced bytes at 5,000 candidates in this fixture (1,834 unique `depends_on` pairs). This excludes allocator/RSS effects and uses lightweight fixture objects; production memory may differ.
- This supports a bounded-workload optimization hypothesis, not real request distributions, production latency, concurrency effects, or end-to-end `run()` improvement.

## Recommendation

A runtime index is promising for larger selected relation sets, but a universal unconditional index may regress very small early-hit requests. Before a runtime patch, collect representative selected-relation/path-pair distributions from real test fixtures or a controlled ReasoningEngine harness. If adopted, consider a small-workload threshold only if it can be specified without changing semantics; preserve `setdefault` first-match behavior and build once per reasoning run.

Do not change traversal limits, relation selection, graph semantics, authorization, workspace predicates, persistence, or API behavior based on this microbenchmark alone.

## Evidence boundary

- Source-level bounds were inspected in `reasoning.py` and `claim_graph.py`.
- The benchmark uses synthetic edge objects and does not initialize the application, SQLite, or `ReasoningEngine`.
- Exact output equivalence passed for all 16 size/scenario combinations.
- The benchmark ran successfully in the analysis runtime; repository pytest, Ruff, and exact-head GitHub Actions were not run or claimed.
- No production performance/SLO or total-memory claim is made.