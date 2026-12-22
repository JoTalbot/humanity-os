# Batched neighbor-read research probe

## Question

Can repeated per-claim neighbor reads be represented as a bounded, workspace-scoped
batch query without changing the returned adjacency mapping?

This follows the source-level scaling hypothesis recorded in PR #982: repeated
neighboring-claim reads may amplify database calls. It is a mechanism probe, not
a production implementation proposal.

## Prototype

Run:

```bash
python benchmarks/benchmark_sqlite_batched_neighbor_reads.py
```

The standard-library-only harness creates an in-memory SQLite fixture with an
index on `(workspace_id, source_claim_id)`, then compares:

- a per-root SELECT with an explicit workspace predicate;
- a bounded `IN (...)` batch SELECT, also with the workspace predicate, chunked
  at 400 root IDs by default.

Both results are normalized into the same root-to-adjacency mapping. The
benchmark asserts exact mapping equality before timing. Query counts are
structural: `N` for per-root reads and `ceil(N / chunk_size)` for batches.

## Preliminary observations

An equivalent local Python 3.13 / SQLite harness (8 edges per root, 40 timed
repetitions) produced the following illustrative medians:

| Roots | Per-root SELECTs | Batched SELECTs | Per-root p50 ms | Batched p50 ms |
|---:|---:|---:|---:|---:|
| 10 | 10 | 1 | 0.0552 | 0.0579 |
| 50 | 50 | 1 | 0.3057 | 0.3026 |
| 100 | 100 | 1 | 0.6059 | 0.5738 |
| 500 | 500 | 2 | 3.7761 | 3.3356 |

The candidate preserved exact adjacency output in all four sizes. The query
count reduction is deterministic; the timing differences are small and host-
specific. At 10 roots, batching was slightly slower; at 500 roots, the observed
median was about 12% lower. The noisy p95 values are not suitable for an SLO or
production performance claim.

## Interpretation and guardrails

- This supports investigating query-count reduction for repeated neighbor reads,
  but does not establish that the production ReasoningEngine currently issues
  this exact query pattern.
- In-process SQLite does not model remote database round trips, concurrent
  writers, lock contention, production row widths, ORM hydration, or full
  request costs.
- The prototype deliberately retains the workspace predicate in both query
  forms. A production adaptation must preserve every existing authorization,
  workspace, visibility, and relation-type predicate; batching must never widen
  scope.
- Chunk size must be bounded against the deployed SQLite variable limit and
  actual request limits. Do not remove existing traversal or fan-out limits.
- Preserve duplicate/order semantics explicitly before considering a production
  change. This fixture has unique source-target pairs and therefore does not
  characterize duplicate-edge behavior.
- No runtime optimization is recommended from this synthetic evidence alone.
  The next useful step is source-level query instrumentation plus a production-
  shaped fixture that proves identical results under real workspace and
  visibility predicates.

## Evidence boundary

The timing table comes from an equivalent local harness execution, not a run of
the committed repository script. The committed script itself is intended to be
run by CI/researchers. No repository pytest, Ruff, full application benchmark,
load test, or exact-head GitHub Actions result is claimed.
