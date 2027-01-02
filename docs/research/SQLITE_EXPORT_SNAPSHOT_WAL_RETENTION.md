# SQLite export-snapshot WAL retention characterization

## Decision

Decision: close

Keep `KnowledgeStore.export_workspace()`'s single read transaction. The
transaction provides a consistent multi-table export snapshot while concurrent
writers may continue. This probe quantifies the expected WAL-retention cost; it
does not establish a correctness defect or justify weakening snapshot
consistency.

## Question

What WAL checkpoint progress and file growth are observable while an
export-like reader keeps one SQLite snapshot open across multiple table scans,
compared with a control that releases the read transaction before concurrent
writes?

## Method

The standard-library benchmark creates a temporary WAL database with three
representative export tables (`knowledge`, `knowledge_revisions`, and
`decisions`). It begins one read transaction and reads all three tables to
establish a snapshot. The held-snapshot case keeps that transaction open while
a writer commits multiple batches across all three tables. The control case
closes its read transaction before the same writes.

After every writer commit, the benchmark records the `PASSIVE` checkpoint tuple
(`busy`, `log_frames`, `checkpointed_frames`), derived uncheckpointed-frame
count, WAL byte size, and commit latency. While the reader remains pinned, it
also attempts `TRUNCATE` and records its status tuple; only then does it release
the reader, run a final `TRUNCATE`, and record final WAL size. A busy pinned
`TRUNCATE` is expected evidence that SQLite will not discard frames still
needed by the active snapshot, not an application failure. Run:

```sh
python benchmarks/probe_sqlite_export_snapshot_wal_retention.py
python benchmarks/probe_sqlite_export_snapshot_wal_retention.py --batches 10 --rows-per-batch 500 --payload-bytes 1024
pytest -q tests/test_sqlite_export_snapshot_wal_retention.py
```

## Interpretation

- A held read snapshot may prevent checkpoint progress beyond the reader's end
  mark; a `PASSIVE` checkpoint can still make partial progress.
- WAL byte size is a high-water observation, not a direct measure of
  uncheckpointed frames; use both the file size and checkpoint tuple.
- The held reader must continue to see the original counts after writer commits,
  while a fresh writer connection sees all committed rows.
- While the reader is pinned, `TRUNCATE` should report busy and leave frames
  available to the snapshot; the benchmark records this tuple explicitly.
- After releasing the reader, a successful `TRUNCATE` should reclaim the WAL
  for this disposable local-filesystem experiment.
- Compare results only with the same SQLite version and workload. This is a
  mechanism probe, not a portable latency or throughput SLO.

## Production connection and limits

`KnowledgeStore.export_workspace()` explicitly begins one transaction before
its schema validation and multi-table export reads. That is a deliberate
snapshot-consistency boundary. Its duration depends on workspace size and
serialization/validation work, and this synthetic probe does not execute the
production export method or measure its Python-side serialization cost.

The benchmark uses one process with separate SQLite reader and writer
connections, three simplified tables, and a local temporary filesystem. It
does not measure production dataset shape, multi-process scheduling, network
filesystems, power-loss durability, or application request latency. The result
is operational capacity evidence only; it does not propose changing connection
timeouts, checkpoint policy, or export transaction semantics.
