# SQLite WAL reader and checkpoint evidence contract — 2026-12-23

## Scope

This follow-up consolidates two previously separate research improvements: bounded writer-result streaming and explicit pinned-reader observations. It is a synthetic, file-backed SQLite probe, not HUMANITY OS application traffic, a production SLO, a durability guarantee, or a recommendation to change production WAL settings.

## Combined measurement contract

- Writers flush latency samples in bounded batches of 128 as they are produced; the parent drains the bounded multiprocessing queue while writers run, before joining child processes.
- Each reader reports a terminal record containing its ID, initial row count, observed row count, derived stable flag, and error text.
- The aggregate reader_snapshots_stable field is derived from the complete observation set. A missing, failed, or unstable reader makes the run fail closed; the report never substitutes a literal success value.
- Reader rollback and connection close occur in a finally block after the snapshot check.
- The CLI --poll-interval-ms controls WAL sidecar sampling only. The legacy --checkpoint-interval-ms remains an alias; neither option schedules a checkpoint.
- Checkpoint progress must be interpreted using log_frames - checkpointed_frames, not busy alone. A PASSIVE sample can report busy=0 while frames remain outstanding behind a pinned reader.

## Why this integration follow-up exists

The latest checkpoint-observability branch had already adopted bounded per-writer sample buffering, but its report still serialized reader_snapshots_stable as a constant. A separate reader-evidence branch had changed this to explicit per-reader terminal observations. This branch combines both properties on a fresh current-main base so neither improvement is lost when the two research lines are considered together.

This is a reporting/evidence correctness issue, not evidence of an SQLite snapshot-isolation defect. The prior reader implementation compared initial and final counts; the gap was that the JSON output did not expose the actual observation.

## Validation boundary

- Source-level integration only in this batch. The benchmark CLI, focused regression, Ruff, pytest, package build, and exact-head Actions CI have not been executed here.
- Existing synthetic measurements from the separate validation note remain tied to their recorded environment and workload; this branch adds no new performance measurements.
- WAL sidecar polling is sampled, not an absolute peak measurement. The post-writer PASSIVE checkpoint is a single observation, not a time series.
- This probe does not test process crash recovery, power loss, filesystem durability, HUMANITY OS store/API behavior, or production latency.

## Decision

Keep the work research-only. Preserve the derived reader evidence and bounded IPC behavior, then require executable stress regression and exact-head quality validation before considering any integration. Do not change production WAL or auto-checkpoint defaults based on these synthetic probes.

## Primary references

- [SQLite Write-Ahead Logging](https://www.sqlite.org/wal.html): WAL readers retain a stable end mark for the lifetime of a read transaction; a checkpoint may stop before frames newer than an active reader's end mark.
- [SQLite PRAGMA documentation](https://www.sqlite.org/pragma.html#pragma_wal_checkpoint): PASSIVE checkpoints make progress without waiting for readers/writers; the returned tuple exposes log-frame and checkpointed-frame counts separately. Interpret the frame delta directly rather than treating the busy field as a completion indicator.
- [sqlite3_wal_checkpoint_v2()](https://www.sqlite.org/c3ref/wal_checkpoint_v2.html): API-level definition of checkpoint modes and output frame counters.

These references support the benchmark's measurement interpretation only. They do not establish application-level HUMANITY OS performance or justify changing production checkpoint policy.

## Local mechanism reproduction (not the benchmark CLI)

A separate standard-library Python reproduction was run to validate the two mechanisms independently of the repository benchmark script:

- Pinned-reader case: the reader opened a snapshot at 1 row; a second connection committed 250 additional rows; the pinned reader still observed 1 row. The concurrent `PASSIVE` checkpoint returned `(busy=0, log_frames=4, checkpointed_frames=3)`; after the reader rolled back, another PASSIVE checkpoint returned `(0, 4, 4)`. This confirms that the frame delta, not `busy` alone, captures incomplete progress in this scenario.
- Bounded IPC case: 3 forked producers each emitted 40 batches of 128 samples through a queue with `maxsize=2`; the parent drained while workers ran. All 15,360 samples and all three terminal records arrived; all workers exited with code 0.
- Environment: Python 3.13.5, SQLite 3.46.1, Linux x86_64, multiprocessing start method `fork`.

This is a focused mechanism reproduction, not execution of `benchmark_sqlite_wal_multiprocess.py`, not the repository's full stress matrix, and not a production workload. The exact benchmark CLI and CI remain pending.
