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
