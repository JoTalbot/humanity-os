# SQLite WAL multiprocess validation — 2026-12-23

## Scope

Follow-up validation for Agent 5's SQLite WAL multiprocess prototype in PR #1200. This is an isolated synthetic benchmark, not HUMANITY OS application traffic, a production SLO, a durability guarantee, or a recommendation to change production SQLite settings.

## Workload and environment

- Python 3.13.5; SQLite 3.46.1; Linux x86_64.
- Multiprocessing start method: `spawn`.
- Two independent writer processes/connections; one query-only reader holding a read transaction pinned before writes.
- `wal_autocheckpoint=0`; 12,000 transactions per writer; one row per transaction; 16-byte payload.
- 24,000 committed transactions and 24,000 final rows.

## Observed result

| Metric | Observation |
|---|---:|
| Writer phase | 1.1176 s |
| Commit latency p50 | 0.0107 ms |
| Commit latency p95 | 0.0325 ms |
| Commit latency p99 | 0.0760 ms |
| Maximum commit latency | 11.6271 ms |
| Maximum sampled WAL sidecar | 118,565,392 bytes |
| PASSIVE checkpoint sample | 1 |
| PASSIVE checkpoint busy | 0 |
| PASSIVE log frames | 28,778 |
| PASSIVE checkpointed frames | 2 |
| PASSIVE uncheckpointed frames | 28,776 |
| Final TRUNCATE checkpoint busy | 0 |
| Final row count | 24,000 |

The reader snapshot remained at its initial row count throughout the writer phase. The single PASSIVE checkpoint was able to report `busy=0` while leaving 28,776 frames uncheckpointed. Therefore, consumers must compare `log_frames` and `checkpointed_frames`; the `busy` field alone is not a sufficient checkpoint-progress indicator. After releasing the pinned reader, the final TRUNCATE checkpoint completed with `busy=0`.

## Measurement contract follow-up

The CLI polling option is named `--poll-interval-ms` because it controls WAL sidecar observation cadence; it does not schedule or execute checkpoints. The former `--checkpoint-interval-ms` spelling is retained as an argparse alias for compatibility. The stress regression now explicitly asserts that a pinned reader can leave PASSIVE checkpoint frames outstanding even when `busy=0`, and that the final TRUNCATE checkpoint clears the WAL frame count.

## IPC deadlock follow-up

The previously reviewed queue deadlock was addressed in PR #1200's current source: writers send bounded batches of 128 latency samples and a terminal record; the parent drains the bounded multiprocessing queue while monitoring the writer phase, before joining child processes. The large-workload regression invokes two writers × 12,000 transactions and asserts 24,000 commits/rows, stable reader snapshot, one PASSIVE sample, and a successful final TRUNCATE checkpoint.

The 24,000-transaction benchmark command completed successfully in an isolated execution environment. This confirms the exercised workload completes and preserves the asserted row/snapshot/checkpoint invariants; it does not establish behavior for every platform, queue implementation, or arbitrary CLI workload size.

## Evidence limits and next steps

- WAL sidecar size is sampled by polling; the maximum is the largest observed sample, not a guaranteed absolute peak between polls.
- The PASSIVE checkpoint is a single post-writer observation while the reader is pinned, not a time series.
- The run does not test power loss, process crash recovery, filesystem durability, HUMANITY OS store/API behavior, or production latency.
- No full repository pytest, Ruff, package build, or GitHub Actions exact-head CI success is claimed in this validation note.
- PR #1200 remains the implementation PR and is still draft; its branch is 16 commits ahead / 4 behind current main at the inspected snapshot. This validation report is based on a fresh branch from current main and does not rebase or rewrite PR #1200.

## CLI naming and regression contract

The sidecar observation cadence is exposed as `--poll-interval-ms`. The previous `--checkpoint-interval-ms` spelling remains an alias for compatibility; neither option initiates a checkpoint. The stress regression asserts that a pinned reader leaves PASSIVE checkpoint frames outstanding, even when the checkpoint reports `busy=0`, and that after reader release a successful TRUNCATE checkpoint reports zero log frames.

## Decision

Keep this work as research-only. Do not change production WAL or auto-checkpoint defaults based on this synthetic sample. Preserve the checkpoint-progress distinction (`busy` vs. remaining frames) in future benchmark interpretation.
