# SQLite planner statistics under workspace cardinality skew

## Question

Do index column order and ANALYZE statistics materially change the query
plan and observed latency for workspace-scoped, state-filtered reads when one
workspace owns most rows?

This is a narrow planner experiment. It does not propose changing production
indexes or SQLite connection policy.

## Probe

Run:

    python benchmarks/probe_sqlite_planner_statistics_skew.py

Optional larger fixture:

    python benchmarks/probe_sqlite_planner_statistics_skew.py --rows 250000 --repeats 15

The stdlib-only probe creates a deterministic in-memory table with a 90/10
dominant-versus-small-workspace distribution (the minority is spread across 100 workspaces) and an 8% active-state ratio. It
compares three composite index orders:

1. (workspace_id, state, created_at DESC, id DESC)
2. (state, workspace_id, created_at DESC, id DESC)
3. (workspace_id, created_at DESC, id DESC, state)

Each index is tested with and without ANALYZE, against a dominant-workspace
query and two small-workspace queries. It records SQLite version, query plan,
median/p95 elapsed time, and result count. The fixed seed makes row
distribution reproducible.

## Interpretation rules

- Treat EXPLAIN QUERY PLAN as the primary structural observation; timing
  from an in-memory database is diagnostic only.
- Compare plans within the same SQLite build. Planner choices can vary by
  SQLite version, compile options, and available statistics.
- The probe does not model disk I/O, cache pressure, concurrent readers or
  writers, WAL checkpointing, row-level authorship predicates, or application
  serialization.
- The three tested indexes are hypotheses, not a claim that any one matches
  the complete production query workload.
- An index that helps this query may increase write amplification and storage
  cost. Do not add it without measuring representative reads and writes.

## Production adoption gates

Before changing a production index:

1. Capture the exact production SQL and existing EXPLAIN QUERY PLAN on a
   copied, privacy-safe database with representative workspace skew.
2. Include all authorization predicates (workspace and private authorship),
   pagination predicates, and deterministic ordering.
3. Measure cold/warm reads, writes, database size, and index-maintenance cost.
4. Verify migration behavior on an existing database and confirm query plans
   after migration.
5. Run the focused regression suite and exact-head CI.

No production behavior, schema, index, or SQLite PRAGMA is changed by this
research. Benchmark execution and repository lint/test validation are pending
in this environment; no numeric result or production performance claim is
made here.
