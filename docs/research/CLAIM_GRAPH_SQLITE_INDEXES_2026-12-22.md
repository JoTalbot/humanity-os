# Claim Graph SQLite index experiment — 2026-12-22

## Executive summary

This research batch evaluates the adjacency lookup used by `ClaimGraphStore.list_relations()`. The production query selects rows where either endpoint matches a claim, optionally filters by workspace, then orders by `created_at DESC, id DESC` and applies a 100-row limit.

The current schema has separate indexes on `(source_claim_id, created_at DESC)` and `(target_claim_id, created_at DESC)`. A deterministic synthetic experiment compared those indexes with two workspace-leading composite candidates and compared the current `OR` predicate with a disjoint `UNION ALL` formulation.

**Observed result:** the composite indexes let SQLite use workspace and endpoint together. The `UNION ALL` variant then avoided a temporary ORDER BY B-tree in the tested SQLite plan. In this fixture it was faster than the current query with candidate indexes, but the benefit is small in absolute terms and comes with a substantial index-footprint increase. This is evidence for a focused follow-up experiment, not a production migration recommendation.

## Source-level query shape

Reviewed `src/humanity_os/claim_graph.py` on main commit `035eba44446f170abf026e7402c6a484a29b0480`.

- The current adjacency predicate is `(source_claim_id = ? OR target_claim_id = ?)`.
- Workspace filtering is added when a workspace is supplied.
- Results are ordered by `created_at DESC, id DESC`, limited to at most 100.
- Existing indexes lead with source or target; neither includes workspace.
- When a principal is supplied, the query also joins both endpoint claims and applies knowledge visibility predicates. That production path is not represented by the synthetic timing below.

## Experiment design

Reproducible harness: `benchmarks/benchmark_claim_graph_indexes.py`.

- Python standard library only; in-memory SQLite.
- 50,000 deterministic synthetic relation rows, 2,000 claim IDs, two workspaces (75% / 25% distribution), fixed seed `20261222`.
- Existing-index case: the two production-shaped endpoint indexes.
- Candidate case: add `(workspace_id, source_claim_id, created_at DESC, id DESC)` and `(workspace_id, target_claim_id, created_at DESC, id DESC)`.
- Compare the current OR query with a disjoint UNION ALL query. The second arm excludes rows whose source already equals the requested claim, preventing duplicate output for self-matching rows; the real schema also disallows self-relations.
- Ten warm-ups and 100 timed repetitions. Both query variants are asserted to return identical ordered rows for the selected fixture.
- Query plans captured with `EXPLAIN QUERY PLAN`.

## Observations

Environment: Python 3.13.5, SQLite 3.46.1, in-memory database, 50,000 rows. Query selected 41 rows in this fixed fixture.

| Indexes | Query | Median ms | p95 ms | Query-plan note |
|---|---|---:|---:|---|
| Existing | Current OR | 0.0421 | 0.1092 | Multi-index OR; temporary B-tree for ORDER BY |
| Existing | Disjoint UNION ALL | 0.0533 | 0.1249 | Both arms use endpoint indexes; temporary B-tree remains |
| Candidate composites added | Current OR | 0.0401 | 0.0717 | Both arms use workspace+endpoint indexes; temporary B-tree remains |
| Candidate composites added | Disjoint UNION ALL | 0.0310 | 0.0744 | Both arms use covering/endpoint composite indexes; no temporary ORDER BY B-tree |

All four variants returned exactly the same 41 ordered rows. The current OR query with candidate indexes improved median by only about 5% versus the existing-index OR baseline in this fixture. The candidate-index UNION ALL variant was about 23% faster in median than candidate-index OR, while p95 was similar. Existing-index UNION ALL was slower than existing-index OR.

The candidate database used 3,630 pages versus 2,256 pages with existing indexes at 4,096 bytes/page (about 61% more pages). This is a whole in-memory database page-count comparison, not a standalone index-size measurement; it indicates meaningful added storage overhead, not an exact production disk-cost estimate.

## Interpretation and limits

1. The strongest plan-level result is not simply “add indexes”: the candidate composites make workspace filtering part of each endpoint lookup, and the disjoint UNION shape lets SQLite merge ordered arms without a temporary sort in this version/build.
2. The current OR query already uses both endpoint indexes. It is not a table scan.
3. The measured absolute times are tens of microseconds in an in-memory fixture. They are not API latency, production throughput, or a realistic disk/WAL workload.
4. The fixture omits production payload size variation, knowledge visibility joins, principal authorization predicates, concurrent writers, cold cache, disk I/O, and insert/update cost.
5. Two additional indexes can increase write amplification and storage. The measured page-count increase is a reason to require a write-heavy and on-disk follow-up before adopting them.
6. Query planner behavior is SQLite-version and statistics dependent. Preserve the captured SQLite version and `ANALYZE` step when reproducing.

## Recommendation

Do not change production schema or query code based on this experiment alone. If pursuing a prototype, test the exact production query including principal visibility joins against a file-backed database, with realistic payload sizes and hub-degree distributions. Measure read median/p95, insert latency, database/WAL size, and result equivalence. Retain the existing OR query unless the full workload shows a repeatable net benefit. Any future change must preserve workspace and principal visibility predicates, ordering, the 100-row bound, and all current semantics.

## Validation boundary

- The committed harness is standard-library-only and has not been run by GitHub Actions in this batch.
- The same fixture/query logic was executed locally for 50,000 rows, 10 warm-ups and 100 repetitions; results above are from that run.
- No production code, schema, migration, authorization, workspace isolation, or CI workflow changed.
- No claim is made that the benchmark harness has passed repository Ruff/pytest or full CI.
