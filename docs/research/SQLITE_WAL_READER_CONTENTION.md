# SQLite WAL reader-contention probe

## Question

How does a long-lived SQLite read snapshot affect passive WAL checkpoint progress and WAL-file growth while a separate connection commits batches?

This matters operationally because HUMANITY OS uses SQLite and explicitly treats live `-wal`/`-shm` sidecars as SQLite-managed state. A reader that keeps an old snapshot open can prevent checkpointing past that reader's end mark. The probe makes that behavior measurable without changing application behavior.

## Run

The probe uses only the Python standard library and creates disposable databases under the system temporary directory:

```bash
python benchmarks/probe_sqlite_wal_reader_contention.py --rows 20000 --batch-size 1000 --payload-bytes 128
```

It runs two isolated scenarios:

1. An open reader connection with no active read transaction.
2. A reader transaction that executes a query before the writer begins, pinning a snapshot until all write batches complete.

For each scenario it reports SQLite version, commit-latency p50/p95, WAL bytes before reader release, the result tuple from `PRAGMA wal_checkpoint(PASSIVE)`, and the result tuple from `PRAGMA wal_checkpoint(TRUNCATE)` after the reader is released. It verifies the final row count.

## Interpretation

- The first checkpoint tuple is SQLite's `(busy, log_frames, checkpointed_frames)` result. It is a checkpoint observation, not a health verdict.
- A pinned reader may limit checkpoint progress and allow the WAL to grow; releasing the reader should allow the subsequent truncating checkpoint to complete.
- Commit latency is measured per batch and includes the local filesystem and SQLite build in the observation.
- Compare the scenarios on the same host and runtime. Repeat runs before drawing conclusions; filesystem cache, SQLite version, page size, payload, batch size, and concurrent host activity all matter.

## Local synthetic measurements (2026-12-23)

The checked-in probe's scenario was independently reproduced with the same SQLite operations on SQLite 3.46.1. Three fresh temporary-database repetitions used 10,000 inserted rows per scenario, 500 rows per committed batch, and 128-byte payloads. Every run verified 10,500 total rows (including 500 seed rows).

- All three idle-reader observations checkpointed 427/427 frames with PASSIVE.
- All three pinned-reader observations checkpointed only 22/427 frames while the snapshot remained open.
- After reader release, TRUNCATE returned (0, 0, 0) in all six scenarios.
- WAL file size before reader release was 1,759,272 bytes in all six scenarios. File size is not a measure of checkpointed bytes: SQLite can retain WAL allocation/high-water size after frames are checkpointed. The checkpoint tuple is the stronger signal in this probe.
- Commit p50/p95 varied between repetitions and did not show a stable direction. Do not infer a latency penalty from these samples.

This was an equivalent local reproduction of the probe's operations, not execution of the checked-in CLI file. The benchmark itself still needs direct execution and exact-head CI.

## Limits and safety

- This is a synthetic single-process benchmark with two SQLite connections and a temporary local database.
- It does not model HUMANITY OS request concurrency, multiple processes, production database size, backup/restore, power loss, or storage-device behavior.
- It does not justify changing journal mode, synchronous settings, checkpoint policy, connection lifetime, or application transaction boundaries.
- No production threshold, SLO, or universal performance claim is proposed.
- The probe never opens the application's configured database and never changes application code or schema.

