# Research: authorship export-guard index selectivity

## Question

Can a partial index reduce the cost of the personal-private branch of the workspace export guard when a workspace has many authorship rows but no foreign private resources?

This follows the metadata-retention finding in Agent 5 PR #2057, but studies query-plan cost rather than deletion semantics. It is not an implementation recommendation.

## Source audit

On main snapshot `fcf9dbb3f948096f07ebd1a7c58a2d3fcd4541aa`:

- Migration 5 creates `idx_resource_authorship_scope(workspace_id, actor_kind, actor_id, visibility)`.
- The aggregate export guard filters the registry by `workspace_id` and contains an OR expression with personal-private resource checks plus system-authored event exceptions.
- The private-resource branch additionally filters `visibility = 'personal_private'` and excludes the requesting human author's own records.
- The existing index has `workspace_id` as its useful leading key, but does not make `visibility` a leading restriction. A partial index over private rows is a plausible alternative for this one branch.
- The full production predicate includes correlated EXISTS branches for revisions, agent events, and memory events. The probe below deliberately isolates only the ordinary personal-private branch.

## Probe

Run:

```sh
python benchmarks/probe_authorship_export_index_envelope.py
```

The standard-library-only probe compares:

1. Current index: `(workspace_id, actor_kind, actor_id, visibility)`.
2. Candidate partial index: `(workspace_id, actor_kind, actor_id) WHERE visibility='personal_private'`.

It builds independent temporary SQLite databases with 10k, 100k, and 300k rows, and private-row fractions of 1%, 10%, and 50%. Every private row belongs to the requesting owner, so the query must exhaust the eligible private subset and return no match. Each case uses 25 repetitions and reports index build time, p50/p95 query time, database size, and EXPLAIN QUERY PLAN.

## Synthetic results

Environment: Python 3.13.5, SQLite 3.46.1. One local execution, 25 repeats per case.

| Rows | Private fraction | Current p50 | Partial p50 | Current DB | Partial DB |
|---:|---:|---:|---:|---:|---:|
| 10,000 | 1% | 0.753 ms | 0.014 ms | 1.31 MB | 0.88 MB |
| 100,000 | 1% | 9.527 ms | 0.093 ms | 13.12 MB | 8.86 MB |
| 300,000 | 1% | 28.496 ms | 0.275 ms | 39.94 MB | 27.09 MB |
| 10,000 | 10% | 1.016 ms | 0.096 ms | 1.34 MB | 0.94 MB |
| 100,000 | 10% | 10.337 ms | 1.002 ms | 13.51 MB | 9.47 MB |
| 300,000 | 10% | 31.651 ms | 3.473 ms | 41.09 MB | 28.92 MB |
| 10,000 | 50% | 0.952 ms | 0.684 ms | 1.51 MB | 1.21 MB |
| 100,000 | 50% | 12.230 ms | 5.705 ms | 15.23 MB | 12.20 MB |
| 300,000 | 50% | 36.660 ms | 18.512 ms | 46.29 MB | 37.21 MB |

The partial index reduced the synthetic full database footprint by roughly 20–32% in these fixtures. Its advantage shrank as the private fraction increased. These figures are machine- and fixture-specific, not production latency or storage forecasts.

Both query plans used a covering index search constrained by `workspace_id`. The partial index made the indexed population smaller; it did not change the predicate's logical semantics.

## Interpretation and limits

- This is evidence that a partial index is worth evaluating against the complete production predicate, not evidence that the current export endpoint is slow.
- The probe omits system-authored event exceptions and their correlated joins. SQLite may choose a different plan for the complete OR predicate.
- It does not model concurrent writes, WAL state, cache temperature, realistic resource-type distribution, multi-workspace databases, disk I/O, or full export serialization.
- It does not measure the impact of orphaned authorship rows; that separate lifecycle finding is tracked in PR #2057.
- No production schema change or index recommendation is made. Before adoption, benchmark the exact production query on representative anonymized data, compare query plans and write amplification, and prove result parity for owner, foreign-private, system-event, and deleted-resource cases.

## Safety and scope

Research-only. The probe opens only temporary databases. No production code, schema, API, tests, dependencies, auth/ACL policy, or CI workflows are changed. Non-owner `/v1/*` remains fail-closed; loopback-only networking and disabled collaborators remain unchanged. No production incident or performance defect is claimed. Agent 5 does not merge.
