# Research: WAL snapshot lifetime and checkpoint progress

## Question

Does a long-lived SQLite WAL read transaction both preserve a stable multi-read view and prevent a passive checkpoint from completing frames written after that reader's snapshot? Does releasing the reader allow a truncating checkpoint to finish?

## Method

Run `python benchmarks/prototype_wal_snapshot_checkpoint_coupling.py`. The probe creates a disposable database, explicitly selects WAL, disables writer auto-checkpointing, establishes a reader snapshot, commits twelve writer inserts, and asks the writer connection for a PASSIVE checkpoint while the reader remains open. It then releases the reader and requests TRUNCATE.

## Observed result

Exact probe execution in the analysis runtime:

- Reader count remains `1 -> 1` across the writer commit.
- Writer sees the committed count `13`.
- With the reader pinned, PASSIVE returned `(busy=0, log_frames=1, checkpointed_frames=0)`: the operation itself was not reported busy, but it did not checkpoint the post-snapshot WAL frame.
- After reader COMMIT, TRUNCATE returned `(0, 0, 0)`.

The tuple must be interpreted as progress, not a boolean success flag: a PASSIVE checkpoint can return `busy=0` while leaving frames uncheckpointed because an older reader snapshot constrains progress.

## Interpretation and design implication

A compare-wide read session has a resource-lifetime cost in WAL mode in addition to its consistency benefit. The orchestration layer should keep the snapshot no longer than required, finish/rollback the read transaction before append-only persistence, and avoid treating `busy == 0` alone as proof that the WAL is fully checkpointed. Operational checkpoint policy should observe both log and checkpointed frame counts.

## Evidence boundary

This is a deterministic mechanism probe against the Python standard-library `sqlite3` binding and a temporary database. It does not establish the production database journal mode, current HUMANITY OS connection lifecycle, production checkpoint policy, throughput/latency impact, or a safe production timeout. The observed frame counts are from this run and are not universal thresholds. No production code, schema, ACL/workspace predicates, WAL defaults, or CI workflow are changed.
