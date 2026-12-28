# SQLite WAL growth under pinned readers

## Question

Does a small `wal_autocheckpoint` threshold bound WAL file growth when a long-lived read transaction pins an older snapshot? Is that threshold shared across connections?

## Method

The standard-library probe opens a WAL writer and a reader, pins the reader snapshot, and commits multiple batches of 4 KiB rows with the writer's `wal_autocheckpoint` set to 8 pages. It samples WAL file size after each commit, releases the reader, then checks checkpoint catch-up and truncation.

Run: `python benchmarks/probe_sqlite_wal_reader_starvation.py`

Tests: `pytest -q tests/test_sqlite_wal_reader_starvation.py`

## Local observation

On Python sqlite3 / SQLite 3.46.1 Linux, six 32-row batches grew the WAL monotonically from 164,832 to 947,632 bytes despite the low auto-checkpoint threshold. After each batch, an explicit PASSIVE checkpoint returned `busy=0` while remaining incomplete: (busy, log frames, checkpointed frames) progressed as (0, 40, 2), (0, 78, 2), (0, 116, 2), (0, 154, 2), (0, 192, 2), and (0, 230, 2). Thus the busy flag alone is not a completion signal, and checkpoint progress did not catch up while the oldest reader remained pinned. After the reader released its snapshot, PASSIVE checkpoint caught up and TRUNCATE reduced the WAL file to zero bytes.

The experiment also verifies that `wal_autocheckpoint` is connection-local: setting it to 8 on the writer leaves a second connection at its default of 1000.

## Interpretation

- `wal_autocheckpoint` is a per-connection trigger threshold, not a hard WAL-size cap or a database-wide setting.
- Automatic checkpoints cannot advance past frames still needed by an older reader; repeated writer commits can therefore grow the WAL while that reader remains active.
- Monitor WAL bytes and checkpoint progress, and observe long-lived read-transaction age. For explicit `wal_checkpoint(PASSIVE)` calls, inspect both frame counts: `busy=0` can coexist with `checkpointed_frames < log_frames`. A low threshold alone is not a starvation-control mechanism.
- Once readers release their snapshots, a checkpoint can catch up. File truncation is a separate action/condition; successful PASSIVE catch-up does not itself promise a zero-byte WAL file.

## Limits

This is a controlled local SQLite experiment, not a production load benchmark. It does not establish portable byte counts, latency distributions, behavior under every VFS/filesystem, or an application-safe policy for interrupting readers. No production checkpoint policy or defaults are changed.
