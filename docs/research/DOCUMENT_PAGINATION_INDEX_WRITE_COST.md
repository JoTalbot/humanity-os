# Documents pagination index: write and storage cost probe

**Status:** research-only. This experiment does not recommend a production index.

## Question

R367 compared read-side query plans for the existing
`documents(workspace_id)` index and a candidate
`documents(workspace_id, created_at DESC, id DESC)` composite index.
The composite shape can avoid a temporary sort and expose the keyset cursor
range on the tested SQLite build. That read-side result is incomplete without
a first-order view of index footprint and insert cost.

## Probe

Run:

```bash
python benchmarks/probe_document_pagination_index_write_cost.py
python benchmarks/probe_document_pagination_index_write_cost.py --rows 500000 --repetitions 10
```

The stdlib-only probe creates two independent in-memory SQLite databases with
identical synthetic rows. One uses the workspace-only index; the other uses
the composite pagination index. It measures one transaction inserting the
same rows, reports per-run elapsed time, total allocated database pages, and
index page bytes via SQLite `dbstat` when that virtual table is available.
It also records the read query plan for the same workspace/order/page shape.

The probe intentionally uses separate databases so index structures do not
coexist and contaminate the size comparison. The table schema and payload
width are synthetic and intentionally small.

## Interpretation limits

- Insert timing is a single bulk transaction in an in-memory database. It is
  not per-row latency, concurrent writer throughput, WAL behavior, fsync cost,
  or a production migration-duration estimate.
- `dbstat` index bytes are omitted as unavailable when SQLite lacks the
  extension; total allocated page bytes remain a coarse database-size signal.
- Total page bytes include table and primary-key structures, not only the
  candidate secondary index.
- The fixture omits the real authorship table and application write path.
  R367's read-side probe remains the source for workspace/principal visibility
  query parity; this write probe must not be used to weaken that predicate.
- Cache state, SQLite build, page size, row width, workspace distribution,
  transaction size, and filesystem all affect results.
- A production decision still needs representative database copies, WAL and
  concurrent-writer tests, index-build/migration duration, disk headroom,
  rollback behavior, and fresh/legacy schema coverage.

## Adoption gate

Treat this as a cost-screening probe only. Consider the composite index only
after repeatable read-side gains are measured on representative data and the
write, storage, migration, and rollback costs are independently acceptable.
No production schema, query, API, dependency, workflow, or runtime code is
changed.

## Isolated scratch observation

An isolated Python scratch implementation equivalent to the probe was run on
Python 3.13.5 / SQLite 3.46.1 with 100,000 synthetic rows, a 4 KiB page size,
and ten repetitions. The median of the measured single-transaction insert
times was 182.17 ms for the workspace-only index and 229.97 ms for the
composite index (about 26.2% higher in this run). SQLite `dbstat` reported
2,215,936 index bytes for the workspace-only index and 9,998,336 bytes for
the composite index, a difference of 7,782,400 bytes (7.42 MiB) per 100,000
rows. Total allocated database pages were 12,029,952 and 19,812,352 bytes,
respectively.

The query plan retained the expected read-side distinction: the workspace
index required a temporary ORDER BY B-tree; the composite index did not.
These are isolated in-memory scratch observations, not execution of the
checked-in CLI, repository tests, concurrent-writer/WAL measurements,
migration timing, or production data. They are directional evidence that
the read-side gain has a meaningful index-footprint and insert-cost trade-off,
not a production forecast or an adoption decision.
