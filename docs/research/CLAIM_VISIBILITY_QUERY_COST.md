# Claim visibility query cost under high-degree skew

## Question

What is the cost of the current bounded neighborhood read's workspace,
relation-authorship, and endpoint visibility predicates as a claim's degree
grows, and can a direction-separated query reduce candidate sorting without
changing the visible top-100 result?

## Current-main source audit

On base `main` HEAD `85645b8a9ff6682c297b71782718734af6699b01`,
`ClaimGraphStore.list_relations()`:

- applies `(r.source_claim_id = ? OR r.target_claim_id = ?)` and workspace scope;
- joins both endpoint claim rows;
- requires a `resource_authorship` row for the relation itself, matching
  `resource_type='claim_relations'`, relation ID, and workspace;
- evaluates a knowledge visibility predicate for both endpoint claims,
  including an authorship lookup for private knowledge;
- sorts by `created_at DESC, id DESC` and then applies the caller's bounded
  limit (maximum 100).

The two directional relation indexes are
`(source_claim_id, created_at DESC)` and
`(target_claim_id, created_at DESC)`. The synthetic source-shaped query plan
reports SQLite's `MULTI-INDEX OR` and a temporary B-tree for the final ordering.

## Probe

Run:

```bash
python benchmarks/probe_claim_visibility_query_cost.py
```

The stdlib-only probe builds an in-memory graph with alternating incoming and
outgoing edges, 10% private endpoint knowledge authored by another principal,
and missing relation-authorship rows for approximately 1/97 of relations.
The query model requires relation authorship and both endpoint visibility
predicates before either directional limit.

It compares:

1. the current OR-shaped query;
2. a research-only split query that applies the same relation-authorship and
   endpoint visibility predicates before taking the newest 100 candidates in
   each direction, unions those disjoint sets, and selects the global newest
   100.

The graph prohibits self-edges, so a relation cannot appear in both directional
sets for the same root. Taking the top 100 from each direction is sufficient
for a global top 100 under the same total ordering. The probe asserts exact
ordered-ID equality before reporting timings.

## Synthetic observation

Python 3.13.5 / SQLite 3.46.1, 7 timed repetitions, in-memory fixture:

| Degree | Visible rows | Current p50 | Split candidate p50 | Ordered IDs |
|---:|---:|---:|---:|---|
| 100 | 89 | 0.3272 ms | 0.2173 ms | identical |
| 1,000 | 100 | 2.5013 ms | 0.5787 ms | identical |
| 10,000 | 100 | 30.9689 ms | 0.5695 ms | identical |

The fixture includes relation-authorship filtering as well as private endpoint
visibility. Timings are host- and fixture-specific; they are not production
latency, throughput, or capacity estimates. Earlier prototype timings that
omitted relation-authorship are superseded and should not be compared directly.

## SQLite planner context

SQLite documents its OR-by-union strategy as `MULTI-INDEX OR` in
`EXPLAIN QUERY PLAN`; the output is a high-level description of the selected
strategy, not a latency guarantee. Its query-planning guide explains that
sorting without an order-compatible index may require collecting and sorting
the result set, while suitable indexes can satisfy ordering directly. The
optimizer guidance recommends refreshing planner statistics with
`PRAGMA optimize` before considering manual query-plan control.

References:
- https://www.sqlite.org/eqp.html
- https://www.sqlite.org/queryplanner.html
- https://www.sqlite.org/optoverview.html

These references support interpretation of the plan markers; they do not
validate the synthetic timings or establish that the split query will be
faster on a production database.

## Interpretation and adoption gates

- A bounded output does not necessarily bound the number of matching
  relations SQLite may inspect and sort before applying `LIMIT 100`.
- The split candidate is promising in this fixture, but no runtime optimization
  is recommended. The earlier compact repeat showed timing variance, and this
  updated fixture now includes the relation-authorship predicate introduced
  on current main.
- This probe does not reproduce all migrations, real data distributions,
  concurrent writers, WAL behavior, page-cache state, or the full application
  connection lifecycle.
- Before any production change, validate against a real migrated database and
  exact production schema/indexes; include mixed incoming/outgoing edges,
  timestamp ties, unauthorized private endpoints, missing relation-authorship
  rows, missing endpoint authorship rows, multiple workspaces, and deterministic
  pagination semantics.
- Preserve relation authorship and both-endpoint workspace/authorship visibility
  before each directional limit. Moving any visibility predicate outside a
  branch-local limit can silently underfill results or change semantics.
- Benchmark write amplification, database size, query plans, and concurrent
  request latency as well as read latency. Do not add indexes or alter runtime
  behavior based on this synthetic probe alone.

## Validation boundary

The checked-in probe was exercised through an equivalent Python 3.13.5 /
SQLite 3.46.1 harness for degrees 100, 1,000, and 10,000. Exact ordered result
IDs matched. The checked-in CLI, repository pytest/Ruff/package checks, exact
production schema, and exact-head GitHub Actions CI have not been run or
confirmed in this batch.

No production runtime, tests, schema, API, dependencies, auth/ACL policy,
workflows, or `main` were changed. Agent 5 does not merge.
