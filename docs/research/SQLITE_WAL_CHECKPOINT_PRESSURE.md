# SQLite WAL checkpoint pressure from a long-lived reader

**Status:** research-only synthetic probe; no production change proposed.  
**Date:** 2026-12-27  
**Owner:** Agent 5

## Question

What happens to a WAL-mode database's TRUNCATE checkpoint when a read transaction keeps an older snapshot open while another connection commits writes? In particular, does releasing that reader allow checkpoint completion without losing committed rows?

## Experiment

The file benchmarks/probe_sqlite_wal_checkpoint_pressure.py creates a temporary WAL database and disables automatic checkpoints for repeatability. It then:

1. Starts a read transaction and performs a read, pinning its snapshot.
2. Commits multiple writer batches on a separate connection.
3. Records the WAL file size and runs PRAGMA wal_checkpoint(TRUNCATE) while the reader remains open.
4. Rolls back and closes the reader, then retries the truncate checkpoint.
5. Verifies the pinned reader saw only its original row count and the final database contains every committed writer row.

The checkpoint result tuple is recorded as (busy, log_frames, checkpointed_frames). The probe requires the pinned-reader attempt to report a non-zero busy indicator and the post-release attempt to report zero. It does not assume a specific frame count because SQLite page layout and runtime versions can vary.

## Contract tests

The file tests/test_sqlite_wal_checkpoint_pressure.py checks the reader-pinning transition, final row conservation, and strict positive workload parameters. The probe uses only Python's standard library; pytest is used only by the test suite.

## Interpretation

A long-lived reader can prevent a truncating checkpoint from completing while newer commits accumulate in the WAL. Releasing the reader removes that specific snapshot constraint, allowing a subsequent checkpoint to complete. This is expected SQLite WAL behavior, not evidence of corruption or a defect in the application.

A non-zero busy result is not itself a data-loss signal. Operational monitoring should distinguish:
- WAL growth and checkpoint lag;
- checkpoint busy/incomplete outcomes;
- writer commit latency;
- application-level reader lifetime.

A checkpoint retry policy must not turn a busy result into permission to delete or replace WAL sidecars. SQLite owns WAL coordination.

## Limits and next measurements

- Synthetic local temporary files; no production database or application store is exercised.
- No multi-process crash, disk-full, power-loss, network filesystem, or storage-cache claims.
- One pinned reader is isolated; mixed readers, concurrent backup, large page counts, and checkpoint modes PASSIVE/FULL/RESTART/TRUNCATE need separate trials.
- The probe does not justify changing SQLite pragmas or adding a background checkpoint worker.

## Decision

Keep production behavior unchanged. Use this as a reproducible mechanism-level probe. Before proposing operational changes, repeat at several database sizes and reader lifetimes, capture WAL bytes, checkpoint frame counts, writer latency distributions, and concurrent online-backup behavior.
