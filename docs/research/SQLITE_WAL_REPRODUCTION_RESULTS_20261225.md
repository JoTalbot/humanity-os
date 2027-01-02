# SQLite WAL cross-process checkpoint reproduction — 2026-12-25

## Purpose

Extend the R60 single-reader/single-writer WAL research with an independent local reproduction at two write volumes: one below and one above SQLite's default automatic-checkpoint threshold. This checks whether a reader snapshot held in a separate process prevents PASSIVE checkpoint progress and whether releasing that reader permits WAL truncation.

This is an independent minimal reproduction of the experiment design, not execution of the checked-in `benchmarks/probe_sqlite_wal_multiprocess.py` file. The reproduction used Python `multiprocessing` with the `fork` start method; the checked-in probe uses `spawn`. It ran against temporary local files, not the deployment filesystem.

## Environment and method

- Python SQLite binding / SQLite library: SQLite 3.46.1.
- Temporary local filesystem database; no HUMANITY OS workspace or production database opened.
- `journal_mode=WAL`, `synchronous=NORMAL`, default `wal_autocheckpoint=1000` pages.
- One writer process, one reader child process.
- Reader begins a read transaction, reads the initial row count to pin its snapshot, and waits on a parent-controlled event.
- Writer commits fixed batches; while the reader is still alive, the writer records `PRAGMA wal_checkpoint(PASSIVE)` and WAL file size.
- Parent releases reader, joins it, runs `PRAGMA wal_checkpoint(TRUNCATE)`, and verifies final row count.
- Three independent trials per workload, each using a fresh temporary database.

## Results

### Workload A: below the default checkpoint threshold

Parameters: 20,000 written rows, 1,000 rows per commit, 128-byte payload, 20 batches, 1,000 seed rows.

| Trial | Commit p50 (ms) | Commit p95 (ms) | PASSIVE tuple (busy, log frames, checkpointed frames) | WAL bytes while pinned | Final rows |
|---:|---:|---:|---:|---:|---:|
| 1 | 3.563 | 7.137 | (0, 752, 0) | 3,098,272 | 21,000 |
| 2 | 0.891 | 1.364 | (0, 752, 0) | 3,098,272 | 21,000 |
| 3 | 1.032 | 4.817 | (0, 752, 0) | 3,098,272 | 21,000 |

### Workload B: above the default checkpoint threshold

Parameters: 80,000 written rows, 1,000 rows per commit, 128-byte payload, 80 batches, 1,000 seed rows.

| Trial | Commit p50 (ms) | Commit p95 (ms) | PASSIVE tuple (busy, log frames, checkpointed frames) | WAL bytes while pinned | Final rows |
|---:|---:|---:|---:|---:|---:|
| 1 | 5.072 | 12.939 | (0, 3,065, 0) | 12,627,832 | 81,000 |
| 2 | 2.165 | 6.514 | (0, 3,065, 0) | 12,627,832 | 81,000 |
| 3 | 0.999 | 2.866 | (0, 3,065, 0) | 12,627,832 | 81,000 |

For all six trials, the post-release TRUNCATE checkpoint returned `(0, 0, 0)`, the reader exited successfully, and the final row count matched the expected total.

## Interpretation

1. The pinned read snapshot prevented the PASSIVE checkpoint from copying frames in both workloads: the observed checkpointed-frame count was zero while the log contained 752 or 3,065 frames.
2. The higher-volume workload crossed the configured 1,000-page auto-checkpoint threshold, yet the pinned reader still prevented checkpoint progress. The WAL grew to 12,627,832 bytes in this synthetic run.
3. After the reader released its snapshot, TRUNCATE completed and the WAL was reset. This is a recovery observation for this temporary database, not crash-durability evidence.
4. Commit latency varied materially between otherwise identical trials. These numbers are environment-specific and are not a stable performance baseline, SLO, capacity estimate, or reason to change checkpoint policy.
5. The result supports the mechanism described by SQLite's WAL documentation: a reader retains an end mark; checkpointing cannot advance past frames needed by an active reader; long-running readers can therefore delay checkpoint completion. WAL mode also permits multiple readers but only one writer at a time.

## Limitations and next experiment

- This was an independent minimal reproduction using `fork`, not the checked-in `spawn` probe. The exact checked-in script still needs to be run from a full checkout.
- The temporary local filesystem is not the target deployment filesystem. Repeat there before drawing operational conclusions.
- The test uses one reader and one writer. It does not model overlapping readers, multiple writer processes, application request scheduling, backup/restore, process crashes, or power loss.
- The observed `busy=0` field must not be read as proof that the checkpoint copied frames: the separate `log_frames` and `checkpointed_frames` values show the actual progress observed here.
- Do not change journal mode, synchronous mode, auto-checkpoint policy, busy timeout, transaction boundaries, or production limits based on these results.

## References

- SQLite WAL: https://www.sqlite.org/wal.html
- SQLite PRAGMA reference: https://www.sqlite.org/pragma.html

The experiment is research-only. It does not implement, test, or accept the production Transactional Outbox, dispatcher, scheduler, or external delivery path.
