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
