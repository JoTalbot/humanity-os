# Claim visibility query cost under high-degree skew

## Question

What is the cost of the current bounded neighborhood read's workspace and
authorship visibility predicates as a claim's degree grows, and can a
direction-separated query reduce candidate sorting without changing the
visible top-100 result?

## Source audit

On base `main` HEAD `1b6efe7b360b5a0a08192f466a7bd74b576bcdac`,
`ClaimGraphStore.list_relations()`:

- applies `(source_claim_id = ? OR target_claim_id = ?)` and workspace scope;
- joins both endpoint claim rows;
- evaluates a correlated knowledge visibility predicate for each endpoint,
  including an authorship lookup for private knowledge;
- sorts by `created_at DESC, id DESC` and then applies the 100-row limit.

The two directional relation indexes are
`(source_claim_id, created_at DESC)` and
`(target_claim_id, created_at DESC)`. The source-level query plan on the
synthetic schema uses SQLite's `MULTI-INDEX OR` and a temporary B-tree for
the final ordering.

## Probe

Run:

```bash
python benchmarks/probe_claim_visibility_query_cost.py
```

The stdlib-only probe builds an in-memory SQLite graph with alternating
incoming/outgoing edges, 10% private endpoint knowledge authored by another
principal, and a visible root. It compares:

1. the current OR-shaped query;
2. a research-only split query that applies the same endpoint visibility
   checks before taking the newest 100 candidates in each direction, unions
   those disjoint sets, and selects the global newest 100.

The graph prohibits self-edges, so a relation cannot appear in both directional
sets for the same root. Taking the top 100 from each direction is sufficient
for a global top 100 under the same total ordering. The probe asserts exact
ordered-ID equality before reporting timings.

## Synthetic observation

Python 3.13 / SQLite 3.46, in-memory schema, 9 timed repetitions after warm-up:

| Degree | Visible rows | Current p50 | Split candidate p50 | Ordered IDs |
|---:|---:|---:|---:|---|
| 100 | 90 | 0.164 ms | 0.224 ms | identical |
| 1,000 | 100 | 5.450 ms | 1.653 ms | identical |
| 10,000 | 100 | 36.989 ms | 0.917 ms | identical |

The current plan reports `MULTI-INDEX OR`, source/target index searches,
and `USE TEMP B-TREE FOR ORDER BY`. Timings are host- and fixture-specific;
they are not production latency, throughput, or capacity estimates.

## Interpretation and adoption gates

- The current query's bounded output does not bound the number of matching
  relations SQLite may inspect and sort before applying `LIMIT 100`.
- The split candidate is slower at degree 100 in this run, then faster at
  larger degrees. It is a query-shape hypothesis, not an approved optimization.
- This probe uses a compact synthetic schema and selected indexes. It does not
  reproduce all migrations, real data distributions, concurrent writers,
  WAL behavior, page-cache state, or full application connection lifecycle.
- Before any production change, validate against a real migrated database and
  exact production schema/indexes; include mixed incoming/outgoing edges,
  timestamp ties, unauthorized private endpoints, missing-authorship rows,
  multiple workspaces, and deterministic pagination semantics.
- Preserve both-endpoint workspace and authorship visibility *before* each
  directional limit. Moving a visibility predicate outside a branch-local
  limit can silently underfill the result and change semantics.
- Benchmark write amplification, database size, query plans, and concurrent
  request latency as well as read latency. Do not add indexes or alter runtime
  behavior based on this synthetic probe alone.

## Validation boundary

The equivalent in-memory Python/SQLite harness was executed on Python 3.13
and SQLite 3.46. Ordered result equality held at degrees 100, 1,000, and
10,000. The checked-in CLI file, repository pytest/Ruff/package checks, exact
production schema, and exact-head GitHub Actions CI have not been run or
confirmed in this connector-only batch.

No production runtime, tests, schema, API, dependencies, auth/ACL policy,
workflows, or `main` were changed. Agent 5 does not merge.
