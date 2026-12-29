# SQLite WAL checkpoint-mode characterization matrix

## Decision

Decision: close

Keep production checkpoint policy unchanged. This probe records mode-specific
observations under a pinned read snapshot; it does not justify changing runtime
defaults, retry policy, or reader-lifetime controls.

## Question

How do SQLite's PASSIVE, FULL, RESTART, and TRUNCATE checkpoint modes report
progress while a separate connection holds an older read snapshot, and what
cleanup is observable after that reader exits?

## Method

The standard-library probe creates a fresh temporary WAL database for each
mode, disables automatic checkpoints, opens a separate read transaction, and
then commits additional rows from a writer connection. It invokes exactly one
checkpoint mode while the reader remains pinned, records the three-column
checkpoint result and WAL byte size, releases the reader, and performs a final
TRUNCATE checkpoint.

Each mode uses an independent database so an earlier checkpoint cannot change
the WAL state observed by a later mode. The probe emits the SQLite runtime
version, pinned snapshot value, checkpoint result tuple (busy, log frames,
checkpointed frames), and WAL byte size.

Run:

```sh
python benchmarks/probe_sqlite_wal_checkpoint_mode_matrix.py
pytest -q tests/test_sqlite_wal_checkpoint_mode_matrix.py
```

## Interpretation

- Treat the checkpoint result tuple as structured progress evidence; do not
  collapse it to a single boolean success signal.
- PASSIVE is intentionally non-blocking and may leave frames outstanding while
  reporting no busy condition.
- FULL, RESTART, and TRUNCATE have stronger completion requirements and can
  report incomplete work when an older reader prevents the required progress.
- A final successful TRUNCATE after releasing the reader is a cleanup invariant
  for this disposable experiment, not a guarantee about arbitrary VFS or
  production workloads.
- Compare results only alongside the SQLite version and workload. Exact frame
  counts and file sizes are not portable constants.

## Limits

This is a local same-process, two-connection mechanism probe. A follow-up
invariant re-reads through the original reader transaction after checkpointing
and confirms it still sees the pre-writer snapshot, while the writer sees all
65 committed rows. On the current local runtime (SQLite 3.46.1), the focused
pytest suite passes (2 tests); the observed status tuple is (0, 4, 3) for
PASSIVE and (1, 4, 3) for FULL, RESTART, and TRUNCATE while pinned. These
values are observations, not portable expectations.

The probe does not measure multi-process scheduling, throughput, latency,
starvation probability, network filesystems, crash recovery, power-loss
durability, or production restore behavior. It is not a performance gate and
changes no production code, schema, API, or defaults.
