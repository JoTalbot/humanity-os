# Production-shaped claim-relation batch-read probe

## Question

Can the current `ClaimGraphStore.list_relations` read pattern be batched without
changing per-claim result semantics?

The production method filters by workspace, checks visibility for both relation
endpoints when a principal is supplied, orders by `created_at DESC, id DESC`,
and applies a per-claim limit (currently at most 100). A naive global `LIMIT`
would change results; this probe uses `ROW_NUMBER() OVER (PARTITION BY claim_id)`
to preserve the per-root limit.

## Prototype

Run:

```bash
python benchmarks/benchmark_claim_relation_batch_reads.py
```

The standard-library-only fixture includes knowledge, claims, resource authorship,
and claim relations. It compares the current per-claim OR query with a bounded
batch CTE over at most 200 requested claim IDs. Both endpoint visibility checks,
workspace filtering, ordering, and the per-root limit are retained. Exact
root-to-payload mappings are asserted equal before timing.

## Reproduction

A reduced reproducible run used Python 3.13, SQLite in-memory, 1,000 claims,
4,000 relations, four timed repetitions, and roots sampled deterministically:

| Roots | Per-claim queries | Batch queries | Per-claim p50 ms | Batch p50 ms |
|---:|---:|---:|---:|---:|
| 10 | 10 | 1 | 9.8951 | 12.6701 |
| 50 | 50 | 1 | 49.9390 | 18.0222 |
| 100 | 100 | 1 | 91.3965 | 28.0684 |
| 300 | 300 | 2 | 282.5306 | 72.4980 |

The output-equivalence assertions passed for all four sizes. In this fixture,
batching was slower for 10 roots and faster for 50–300 roots. These timings are
synthetic and sensitive to SQLite query planning, fixture indexes, cache state,
and machine load; they are not production latency or SLO evidence.

## Interpretation and guardrails

- This is a more production-shaped follow-up to the simpler adjacency probe in
  `SQLITE_BATCHED_NEIGHBOR_READ_RESEARCH.md`. It models the current read
  predicates and per-root cap, but it does not execute the application store.
- Query-count reduction is structural: N single-root calls versus
  `ceil(N / 200)` batch calls. The timing result is only a local signal.
- The CTE emits a relation once for each requested endpoint it touches. That is
  intentional: each root's adjacency list must include the relation, including
  when both endpoints are in the requested set.
- A production change must preserve the actual deployed schema, workspace and
  authorization predicates, relation ordering, duplicate behavior, and the
  current 100-row per-root cap. SQLite variable limits and window-function
  availability must be verified for supported runtimes.
- The current implementation also opens a connection per `list_relations`
  call. This probe does not separate connection setup from query execution.
- No runtime optimization is recommended yet. Next evidence should come from
  instrumentation at the real ReasoningEngine call sites and a benchmark using
  a database created by the repository's migrations.

## Validation boundary

The probe was syntax-compiled and executed locally. Equivalence assertions
passed for all reported root counts. The reduced run used four timed
repetitions; a larger 20-repeat run exceeded the execution time budget and is
not claimed. No repository pytest, Ruff, application integration test, or
exact-head GitHub Actions result is claimed.
