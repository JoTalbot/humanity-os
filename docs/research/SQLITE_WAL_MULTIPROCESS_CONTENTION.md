# SQLite WAL cross-process reader contention

## Research question

Does a read transaction pinned by a separate operating-system process constrain passive WAL checkpoint progress while another process commits batches, and does releasing that reader permit a truncating checkpoint?

The existing `probe_sqlite_wal_reader_contention.py` uses two connections in one process. That isolates SQLite snapshot behavior but does not exercise process boundaries or independent connection lifetimes. This companion probe adds that missing dimension without touching application code.

## Run

```bash
python benchmarks/probe_sqlite_wal_multiprocess.py --rows 20000 --batch-size 1000 --payload-bytes 128 --trials 5
```

The parent creates a disposable WAL database, seeds and checkpoints it, then starts a spawned child process. The probe leaves SQLite's default automatic-checkpoint setting unchanged and reports `PRAGMA wal_autocheckpoint` in every trial. SQLite normally defaults this threshold to 1,000 pages; automatic checkpoints are PASSIVE, so writer commit-latency samples include any auto-checkpoint work triggered by commits. This is deliberate default-configuration observation, not an isolated measurement of raw commit cost. The child opens its own connection, begins a read transaction, reads the row count to pin a snapshot, and waits on a parent-controlled inter-process event. The parent commits write batches and records per-batch latency, verifies the child is still alive, then observes `PRAGMA wal_checkpoint(PASSIVE)` and WAL file size while the child remains pinned. It releases the child, joins it, runs `wal_checkpoint(TRUNCATE)`, and verifies the final row count.

## Correctness guard discovered during static review

The first prototype used a 30-second timeout inside the child. A sufficiently large or slow write workload could outlast that timeout, allowing the child to exit cleanly before the parent measured the supposedly pinned checkpoint. The result would then be mislabeled evidence. The probe now waits for the parent-owned release event without a child-side expiry, verifies the initial snapshot row count, and checks that the reader process is still alive immediately before the pinned checkpoint. The parent releases the child in a `finally` block and retains bounded join/termination cleanup.

This guard improves the validity of the synthetic observation; it is not evidence that any production workload currently experiences checkpoint starvation.

## Reading the output

- SQLite checkpoint tuples are `(busy, log_frames, checkpointed_frames)`; they are more informative than WAL file size alone.
- The pinned-reader observation is valid only if the child reports the expected initial row count and is alive immediately before the passive checkpoint.
- A lower checkpointed-frame count while the snapshot is pinned is evidence of reader/checkpoint interaction for that SQLite build and workload, not a universal performance guarantee.
- The post-release TRUNCATE tuple and final row count are recovery observations. They do not prove crash durability or application-level backup correctness.
- Commit p50/p95 describe this synthetic writer loop and local filesystem only; because auto-checkpoint remains enabled, they include any automatic PASSIVE checkpoint work. Do not interpret them as raw commit-only latency. The default is three independent trials, each with a fresh temporary database and child process; the JSON retains each trial and reports medians across trials. Use the same host/filesystem and parameters when comparing runs.

## Limits

This remains a single-writer, single-reader synthetic probe. It does not model multiple readers, multiple writers, application request scheduling, network filesystems, power loss, production database sizes, or backup/restore. It does not justify changing journal mode, synchronous mode, busy timeout, checkpoint policy, or transaction boundaries. No production threshold, SLO, or capacity claim is proposed.

The official SQLite WAL and PRAGMA references describe reader end marks, checkpoint progress limits, and the default 1,000-page auto-checkpoint: https://www.sqlite.org/wal.html and https://www.sqlite.org/pragma.html. The probe has not been executed in the connector-only authoring environment. Earlier exact-head CI/review evidence predates the correctness-guard update and does not transfer to the new commit. CI validates repository quality, not the experiment outcome. A fresh exact-head CI/review and a full-checkout run with repeated trials on the target deployment filesystem are separate evidence gates.
