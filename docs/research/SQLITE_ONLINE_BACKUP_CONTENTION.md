# SQLite online-backup consistency and writer contention

**Status:** research prototype; no production change proposed.  
**Date:** 2026-12-23  
**Owner:** Agent 5

## Question

Does the current `KnowledgeStore.backup()` approach produce a transaction-consistent snapshot while another local process writes to the same SQLite database, and what writer latency is visible in a small WAL workload?

## Production path inspected

`src/humanity_os/store.py` implements `KnowledgeStore.backup()` by:

1. Creating the destination exclusively with `O_CREAT | O_EXCL | O_WRONLY` and mode `0600`.
2. Opening source and destination SQLite connections.
3. Calling `source.backup(target)` without a page limit (Python's default `pages=-1`).
4. Running `PRAGMA integrity_check` on the destination and requiring the `knowledge` table.
5. Removing the incomplete destination if an exception occurs.

The backup method uses SQLite's online backup API rather than copying the database file and WAL sidecars independently. This is the correct primitive to investigate for a live database; copying only the main database file while WAL writes are active would not represent a safe snapshot procedure.

## Prototype

`benchmarks/probe_sqlite_backup_writer_contention.py` creates a temporary WAL database with a seed transaction and a concurrent writer. Each writer transaction inserts a batch marker and all rows for that batch atomically. The probe performs an online backup and verifies:

- `PRAGMA integrity_check` returns `ok`;
- every batch marker in the snapshot has exactly its declared number of rows;
- there are no records without a matching batch marker;
- the final source database contains more rows than the snapshot when writes continue after the snapshot point.

`--pages-per-step -1` models the production default (single backup step); a positive value requests incremental backup steps. The script also records backup duration and writer commit median/p95/max latency. It is a standalone synthetic experiment, not a production test.

## Observed synthetic run

Environment: Python 3.13.5, SQLite 3.46.1, local temporary filesystem.

An equivalent standard-library harness exercised 8,000 seed rows, 200 writer transactions of 100 rows each, 1 KiB payloads, and a 10 ms inter-transaction delay. Both the production-default (`pages=-1`) and incremental (`pages=128`) modes passed integrity and atomic-batch checks.

| Mode | Backup duration | Snapshot rows | Final rows | Writer commit p95 | Writer max |
|---|---:|---:|---:|---:|---:|
| `pages=-1` | 28.0 ms | 8,100 | 28,000 | 2.005 ms | 13.597 ms |
| `pages=128` | 25.8 ms | 8,100 | 28,000 | 2.751 ms | 15.142 ms |

The snapshot contained the seed plus the first committed writer batch, while the source continued to 28,000 rows. No partial batch appeared. This is direct evidence from one synthetic run that the snapshot boundary was transaction-consistent and writers continued making progress during the backup.

## Interpretation and limits

- No correctness defect in `KnowledgeStore.backup()` was reproduced.
- This small run does not establish a meaningful performance advantage for incremental stepping. The observed latency differences are too small and workload-dependent to justify changing production behavior.
- It does not characterize large databases, slow disks, concurrent readers, long-lived read transactions, checkpoint pressure, disk-full behavior, process termination, power loss, network filesystems, or restore-time durability.
- The committed probe is parameterized for larger loads. Repeated runs across database sizes and page-step values are required before drawing performance conclusions.
- The probe uses temporary local files and a synthetic schema; it is not a test of every table, migration, export invariant, or the full `KnowledgeStore` application.

## Recommendation

Keep the current online-backup API and destination safety checks unchanged. Treat this as baseline evidence only. Before considering a production change, run repeated size-scaled trials (for example 8 MiB, 64 MiB, and 256 MiB), capture writer latency distributions and WAL growth, include concurrent readers/checkpoint activity, and validate restore plus application-level invariants. Do not infer multi-host or network-filesystem safety from this local experiment.
