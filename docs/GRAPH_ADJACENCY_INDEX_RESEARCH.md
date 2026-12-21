# SQLite graph adjacency index research

## Question

Can a composite index that includes the workspace predicate and deterministic tie-break key improve the bounded bidirectional adjacency query used by `ClaimGraphStore.list_relations()`?

The production query shape filters by workspace and either endpoint, orders by `created_at DESC, id DESC`, and returns at most 100 rows. The current schema has separate endpoint/time indexes. The prototype compares those indexes with endpoint/workspace/time/id composites.

## Reproduction

Run:

```bash
python benchmarks/benchmark_graph_adjacency_indexes.py
```

The dependency-free fixture creates two equivalent temporary WAL databases with 60,000 deterministic relation rows, 600 claim IDs, and an 80/20 workspace distribution. It warms each query path, then runs nine repetitions of 300 identical endpoint probes. Before reporting timing, it asserts identical ordered relation-ID results across both layouts and emits a SHA-256 result signature plus each `EXPLAIN QUERY PLAN`.

## Local observation

Executed with the environment's Python `sqlite3` module. Both layouts returned the same ordered result signature and an average of 100 rows per probe.

- Current indexes: median 61.302 ms across 300 probes (nine repetitions).
- Composite candidate: median 67.120 ms across 300 probes (nine repetitions).
- The observed timing ratio was 0.913 (baseline/candidate); the candidate was slower in this run.
- Both plans used `MULTI-INDEX OR` and both still reported `USE TEMP B-TREE FOR ORDER BY`.
- The candidate plan did use workspace-aware endpoint index lookups; it did not eliminate the final sort.

A prior exploratory run on the same fixture showed a different timing direction (about 1.215x baseline/candidate), demonstrating that this small local timing comparison is noisy. Do not interpret either run as a stable speedup or slowdown.

## Findings and limits

1. The current planner already uses both endpoint indexes through `MULTI-INDEX OR`.
2. Adding workspace and tie-break columns changes the index lookup detail but did not remove the temporary ordering structure.
3. The fixture is synthetic and does not include production authorship/visibility joins, real payload sizes, production cardinality/skew, concurrent writes, migration cost, or storage overhead.
4. There is no evidence here to justify a production index migration. A follow-up must use a copied production-shaped database, representative workspace skew and degree distributions, warm/cold cache runs, index-size measurements, and differential tests for ACL predicates and exact ordering.

## Safety boundary

Research-only benchmark and documentation. No production schema, query, API, authorization policy, graph limit, WAL setting, or runtime code is changed. No throughput or production-readiness claim is made.


## Follow-up: split endpoint Top-K merge under degree skew

Added `benchmarks/benchmark_graph_adjacency_topk_merge.py`:

```bash
python benchmarks/benchmark_graph_adjacency_topk_merge.py
```

The follow-up compares three equivalent strategies for a workspace-scoped bidirectional lookup:

1. Current endpoint/time indexes with the original `source = ? OR target = ?` query.
2. Composite endpoint/workspace/time/id indexes with the same OR query.
3. Two independent endpoint queries, each ordered and limited to K, followed by an in-process Top-K merge.

The fixture contains 60,000 rows, 600 claim IDs, and eight equally sized workspaces. It runs both uniform endpoint assignment and a skewed distribution where 80% of endpoint references target 5% of claim IDs. Each of the four distribution/limit scenarios uses 160 identical probes, K=10 or K=100, seven repetitions, and randomized strategy order. Three independent complete invocations were run. Before timing, all three strategies must return identical ordered relation-ID signatures for every probe and limit. The fixture also rejects overlap between source and target result branches; this relies on the production relation invariant that a row cannot have the same claim at both endpoints.

Environment: Python 3.13.5, SQLite 3.46.1, Linux x86_64.

Median of the three per-invocation medians (milliseconds for 160 probes):

| Endpoint distribution | K | Current indexes + OR | Composite indexes + OR | Composite indexes + split Top-K |
|---|---:|---:|---:|---:|
| Uniform | 10 | 37.792 | 4.681 | 4.909 |
| Uniform | 100 | 36.344 | 6.142 | 5.941 |
| Skewed | 10 | 369.879 | 19.415 | 5.774 |
| Skewed | 100 | 401.658 | 34.151 | 39.932 |

All ordered-result signatures matched in all scenarios. Query plans show that both OR strategies still use `MULTI-INDEX OR` and a temporary B-tree for ordering. Each split branch uses its corresponding composite index as a covering index and does not report a temporary ORDER BY B-tree.

### Interpretation

- Workspace selectivity matters: this fixture assigns 12.5% of rows to each workspace, so the composite indexes can filter the workspace within each endpoint lookup. The current endpoint-only indexes cannot do that. This differs from the earlier 80/20 workspace fixture and helps explain why index timing is workload-dependent.
- Splitting the endpoint reads is not a universal win. Under uniform degree, split Top-K is effectively tied with composite OR. Under skew and K=10, split Top-K is about 3.36x faster than composite OR in this local fixture. At K=100, split Top-K is about 17% slower.
- The likely trade-off is bounded candidate materialization: split Top-K reads at most 2K rows and avoids SQLite's combined OR sort, but adds a second query and Python merge overhead. Small K benefits most when a few high-degree nodes produce many matching rows; larger K can erase the gain.
- The old-index vs composite-index timing gap is especially large in this selective-workspace fixture, but it is not a production index-migration recommendation. The data is synthetic, all rows are small, and timings are local microbenchmark observations.

### Production parity gaps / next gates

This is not a drop-in implementation for `ClaimGraphStore.list_relations()`. The production method also supports an omitted workspace filter and, when a principal is supplied, applies private-knowledge visibility predicates through both endpoint claims. Neither case is represented in this benchmark. A production-shaped differential prototype must preserve both visibility branches, workspace scoping, the no-claim filter path, deterministic `created_at DESC, id DESC` order, and the 100-row cap. It must also measure index storage/write amplification and use realistic degree/workspace distributions before recommending a query or schema change.

No production query, schema, index, graph limit, authorization behavior, WAL setting, or runtime code was changed.
