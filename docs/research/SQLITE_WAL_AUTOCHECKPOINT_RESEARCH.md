# SQLite WAL auto-checkpoint latency and retained-footprint probe

## Question

How does the per-writer `wal_autocheckpoint` page threshold affect transaction latency and observed WAL growth in a small file-backed workload, and what changes when a long-lived reader pins an older snapshot?

This is a mechanism probe to help scope future application-level measurements. It does not recommend changing HUMANITY OS SQLite defaults.

## Method

Run `python benchmarks/benchmark_sqlite_wal_autocheckpoint.py`. The dependency-free harness creates a fresh temporary database for every cell and compares thresholds 0 (disabled), 100, 1,000, and 5,000 pages, with and without a pinned read transaction.

- Python 3.13.5, SQLite 3.46.1, Linux x86_64.
- Three repeats per cell; 120 transactions per repeat; eight 4 KiB payload rows per transaction.
- One writer connection, `journal_mode=WAL`, `synchronous=NORMAL`, `busy_timeout=15000`.
- Each timed sample includes `BEGIN IMMEDIATE`, eight inserts, and `COMMIT`; it is not COMMIT-only latency.
- The pinned reader begins and reads the empty table before the writer workload, then verifies its snapshot remains unchanged.
- WAL and database file sizes are sampled after each writer commit. After the reader is released, the harness executes `wal_checkpoint(TRUNCATE)` and checks that it is not busy.
- Percentiles use nearest-rank indexing. Each cell aggregates 360 transaction samples across its three fresh-database repeats.

## Observed results

Aggregate transaction latency (milliseconds):

| Auto-checkpoint pages | Reader pinned | p50 | p95 | p99 | max |
|---:|:---:|---:|---:|---:|---:|
| 0 (disabled) | no | 0.0527 | 0.3073 | 0.4056 | 0.6354 |
| 0 (disabled) | yes | 0.0449 | 0.1138 | 0.1853 | 0.4091 |
| 100 | no | 0.0414 | 2.1647 | 3.2355 | 5.3507 |
| 100 | yes | 0.0504 | 0.2416 | 0.3586 | 0.7169 |
| 1,000 | no | 0.0444 | 0.1412 | 0.5571 | 12.8237 |
| 1,000 | yes | 0.0448 | 0.1223 | 0.3918 | 1.7970 |
| 5,000 | no | 0.0444 | 0.1360 | 0.2962 | 1.1815 |
| 5,000 | yes | 0.0432 | 0.0887 | 0.1924 | 0.4493 |

Observed maximum WAL sidecar bytes during the run:

| Auto-checkpoint pages | Reader not pinned | Reader pinned |
|---:|---:|---:|
| 0 (disabled) | 5,446,672 | 5,446,672 |
| 100 | 453,232 | 5,446,672 |
| 1,000 | 4,132,392 | 5,446,672 |
| 5,000 | 5,446,672 | 5,446,672 |

The pinned-reader snapshot remained stable in every pinned case. All final TRUNCATE checkpoints reported `busy=0`, and each run observed all 960 committed rows after the reader was released.

## Interpretation

1. With no pinned reader, the 100-page threshold bounded the observed WAL sidecar much more tightly in this fixture, but its p95/p99 transaction samples were higher. This is consistent with auto-checkpoint work being paid by writer commits; it is not proof of a stable latency penalty.
2. With a reader pinning the initial snapshot, all thresholds accumulated the same observed maximum WAL size in this workload. A low auto-checkpoint threshold cannot reclaim frames still needed by the oldest reader.
3. The 1,000-page/no-reader cell had a large maximum outlier (12.8 ms) despite a much lower p95. The host is not isolated, and the latency ordering is not stable enough to choose a production threshold.
4. Disabling auto-checkpoint allows WAL growth to the end-of-workload size in this fixture. A separate checkpoint policy would need explicit ownership, scheduling, busy handling, and observability.

## Evidence boundary and next gates

- This is a local synthetic microbenchmark, not a HUMANITY OS store/API workload or production SLO.
- It uses one writer, one optional reader, small fixed-size payloads, one filesystem/runtime, and `synchronous=NORMAL`. It does not model multiple application processes, varied transaction sizes, real graph/document rows, filesystem durability, power loss, backup/restore, or production reader lifetimes.
- `os._exit`/process termination is not tested; no crash-recovery or durability claim is made.
- Do not change production `wal_autocheckpoint`, `synchronous`, connection lifecycle, or checkpoint policy from these results.
- Before any operational decision, execute a committed harness against representative store operations; vary reader age and writer count; measure checkpoint frames/busy status, WAL bytes, DB+WAL footprint, and transaction p50/p95/p99 over longer randomized runs; then validate exact application semantics and CI.

## Reproduction

```bash
python benchmarks/benchmark_sqlite_wal_autocheckpoint.py
```
