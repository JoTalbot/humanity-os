# SQLite WAL cross-process reader contention

## Research question

Does a read transaction pinned by a separate operating-system process constrain passive WAL checkpoint progress while another process commits batches, and does releasing that reader permit a truncating checkpoint?

The existing `probe_sqlite_wal_reader_contention.py` uses two connections in one process. That isolates SQLite snapshot behavior but does not exercise process boundaries or independent connection lifetimes. This companion probe adds that missing dimension without touching application code.

## Run

```bash
python benchmarks/probe_sqlite_wal_multiprocess.py --rows 20000 --batch-size 1000 --payload-bytes 128 --trials 5
```

The parent creates a disposable WAL database, seeds and checkpoints it, then starts a spawned child process. The child opens its own connection, begins a read transaction, reads the row count to pin a snapshot, and waits on an inter-process event. The parent commits write batches and records per-batch latency, then observes `PRAGMA wal_checkpoint(PASSIVE)` and the WAL file size while the child remains pinned. It releases the child, joins it, runs `wal_checkpoint(TRUNCATE)`, and verifies the final row count.

## Reading the output

- SQLite checkpoint tuples are `(busy, log_frames, checkpointed_frames)`; they are more informative than WAL file size alone.
- The pinned-reader observation is valid only if the child reports a snapshot row count and exits cleanly after release.
- A lower checkpointed-frame count while the snapshot is pinned is evidence of reader/checkpoint interaction for that SQLite build and workload, not a universal performance guarantee.
- The post-release TRUNCATE tuple and final row count are recovery observations. They do not prove crash durability or application-level backup correctness.
- Commit p50/p95 describe this synthetic writer loop and local filesystem only. The default is three independent trials, each with a fresh temporary database and child process; the JSON retains each trial and reports medians across trials. Use the same host/filesystem and parameters when comparing runs.

## Limits

This remains a single-writer, single-reader synthetic probe. It does not model multiple readers, multiple writers, application request scheduling, network filesystems, power loss, production database sizes, or backup/restore. It does not justify changing journal mode, synchronous mode, busy timeout, checkpoint policy, or transaction boundaries. No production threshold, SLO, or capacity claim is proposed.

The probe has not been executed in the connector-only authoring environment. Exact-head CI validates repository quality, not the experiment outcome. A full-checkout run with repeated trials on the target deployment filesystem is a separate evidence gate.
