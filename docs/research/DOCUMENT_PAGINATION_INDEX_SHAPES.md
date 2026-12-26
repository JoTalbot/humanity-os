# Workspace-scoped document keyset pagination: index-shape experiment

**Status:** research-only. No production index or query change is proposed as accepted.

## Question

The Documents library's keyset pagination uses deterministic
`created_at DESC, id DESC` ordering, a workspace equality predicate, a
workspace/principal-bound opaque cursor, and a per-document authorship
`EXISTS` predicate. The current schema creates a general
`documents(workspace_id)` index during workspace migration. Does a composite
index matching the equality and ordering keys improve deep-page traversal, and
does SQLite exploit a row-value cursor predicate more directly than the
equivalent OR-expanded predicate?

## Query variants

The standalone probe mirrors the relevant SQL shape and compares:

1. Existing workspace-only index with
   `created_at < ? OR (created_at = ? AND id < ?)`.
2. Composite index
   `(workspace_id, created_at DESC, id DESC)` with the same OR predicate.
3. The same composite index with row-value predicate
   `(created_at, id) < (?, ?)`.

All variants retain the same workspace equality, authorship visibility
predicate, stable ordering, page limit, and deep cursor. The fixture distributes
rows across ten workspaces and includes personal-private rows owned by another
principal. Exact ordered result IDs are compared before timing is reported.

## Reproduction

```bash
python benchmarks/probe_document_pagination_indexes.py
python benchmarks/probe_document_pagination_indexes.py --rows 500000 --repetitions 25
```

The JSON report includes SQLite version, fixture dimensions, query plans,
result count, and p50/p95 samples. The probe uses an in-memory synthetic
database and a warmed connection. It is a query-shape experiment, not an
application endpoint benchmark.

## Interpretation limits

- Synthetic row widths, workspace distribution, visibility mix, cache warmth,
  and database size may differ from real deployments.
- The benchmark excludes HTTP serialization, cursor encode/decode, connection
  creation, disk I/O, concurrent writers, and browser behavior.
- It does not establish a user-facing latency SLO or justify a production
  migration by itself.
- The OR predicate and row-value predicate must remain result-equivalent for
  the exact SQLite versions supported by the project; query-plan text is
  diagnostic and may vary by SQLite release.
- Any production index needs write-amplification, database-size, migration
  duration, legacy-schema compatibility, and rollback analysis.
- The authorship predicate remains mandatory. An optimization must never
  move workspace or principal visibility filtering after candidate retrieval.

## Adoption gate

Only consider a production composite index if representative local and
deployment-like fixtures show a repeatable material benefit, exact result
parity holds, write/storage costs are measured, and migration behavior is
covered for fresh and legacy databases. Keep the existing query as the
correctness reference until then.

No production source, schema, API, dependency, workflow, or runtime behavior is
changed by this experiment.

## Isolated scratch observation

An isolated Python scratch run using the same fixture shape, predicates,
workspace distribution, authorship filter, and SQLite query plans (Python
3.13.5 / SQLite 3.46.1; 100,000 synthetic rows; 10 workspaces; 30-row page
at approximately 90% cursor depth; 15 repetitions) produced the following
single-run observations:

| Variant | p50 (ms) | p95 (ms) | Query-plan observation |
|---|---:|---:|---|
| Workspace-only index + OR cursor | 12.0578 | 16.3206 | Workspace index search plus temporary B-tree for ORDER BY |
| Composite index + OR cursor | 1.0028 | 5.3208 | Composite index search; no temporary sort, but no cursor range in plan; table-row lookups remain |
| Composite index + row-value cursor | 0.0675 | 0.3472 | Composite index search with `(created_at,id)` cursor range; table-row lookups remain |

Neither composite-index plan is covering: the probe selects document payload columns (`filename`, `media_type`, `content_hash`, counts, and `status`) that are not present in the index, so SQLite must still visit table rows. The improvement described here is about avoiding a temporary sort and exposing a cursor range, not index-only retrieval. A covering-index experiment would require a separate index-width/write-amplification study and is intentionally out of scope.

All three SQL shapes returned the same ordered 30 IDs in the scratch run.
These timings are not the checked-in CLI's output, a controlled multi-process
benchmark, or a production result. They are hypothesis-generating evidence
that the row-value predicate can expose a tighter range scan to this SQLite
build. The checked-in CLI and CI smoke test were added but not executed in
this connector-backed batch; rerun them locally and on exact final HEAD before
using the numbers for an engineering decision.


## Follow-up scratch replication

A second isolated Python 3.13.5 / SQLite 3.46.1 run reproduced the three query shapes with the same 100,000-row fixture, 10 workspaces, 90%-depth cursor, 30-row page and 15 repetitions. It again returned 30 identical ordered IDs for each variant:

| Variant | p50 (ms) | p95 (ms) | Plan evidence |
|---|---:|---:|---|
| Workspace-only + OR | 12.3260 | 15.4396 | workspace index lookup; temporary B-tree for ORDER BY |
| Composite + OR | 0.9616 | 1.2914 | composite index lookup; no temporary sort; no cursor range |
| Composite + row-value | 0.0699 | 0.2114 | composite index lookup with `(created_at,id)` range; no temporary sort |

This replication was executed as an isolated Python scratch script equivalent to the checked-in probe, not by running the checked-in CLI or repository tests. It is a repeatability check for the SQL/plan observation on this SQLite build, not a controlled benchmark or production forecast. The composite index is not covering; payload table lookups remain.
