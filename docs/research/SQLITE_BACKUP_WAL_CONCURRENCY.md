# SQLite online backup under concurrent WAL activity

## Question

What happens when Python's SQLite online backup API runs while a separate connection commits WAL writes and another connection issues PASSIVE checkpoints?

## Method

- Runtime: Python standard-library sqlite3; local run used SQLite 3.46.1 on Linux.
- Source database uses WAL mode and disables automatic checkpointing.
- A backup copies one page per step to keep the operation observable.
- An independent writer commits bounded batches while a third connection repeatedly requests PASSIVE checkpoints.
- The destination is checked with PRAGMA integrity_check; source and backup row counts are recorded.
- The probe uses temporary databases only. It does not modify live application databases or manipulate sidecar files directly.

## Observations

A deterministic local run with 256 initial rows and a writer transaction adding three rows from the backup progress callback completed with 259 rows in both source and backup. The backup restarted/reconciled its copy after the concurrent commit and integrity_check returned ok in six repeated runs.

An eight-trial threaded stress sample used 120 initial rows, 32 KB payloads, up to 20 writer commits, one-page backup steps, and a concurrent PASSIVE checkpointer. All eight backups completed without SQLite errors and every destination passed integrity_check. Depending on scheduling, the backup contained a consistent point-in-time subset of committed writes (128–140 rows); the source later contained 129–140 rows. Some checkpoint attempts returned busy=1 with frame counts -1/-1 while backup activity overlapped; other attempts progressed with busy=0. No writer errors were observed.

These are local observations, not a guarantee for every SQLite VFS, filesystem, Python build, or workload. The backup's row count need not equal the source's final row count: writes committed after the backup snapshot are not necessarily part of that backup. Integrity is the relevant consistency check, not equality with a later live source count.

## Operational implications

1. Use SQLite's online backup API rather than copying only the main .db file while WAL mode is active.
2. Treat backup as a consistent snapshot, not as a promise to include every commit that occurs until the API returns.
3. Interpret checkpoint status as a tuple: busy, WAL frame count, and checkpointed frame count. A busy result can be transient under backup/read activity; a busy=0 result alone does not describe whether all frames were checkpointed.
4. Do not rename, unlink, replace, or independently copy -wal / -shm while SQLite connections are active. This probe deliberately does not attempt sidecar tampering; doing so bypasses SQLite's VFS and locking protocol and needs a separate isolated crash-consistency study.
5. Keep the earlier descriptor-pinning result separate from WAL correctness. /proc/self/fd pins a main database inode on Linux, but does not itself establish safe, portable WAL/SHM sidecar identity or locking.

## Limits and next validation

- Single local Linux/Python/SQLite configuration; no cross-platform or alternate-VFS coverage.
- Small synthetic workload; no production latency or throughput claims.
- The threaded stress sample is scheduling-sensitive and should be rerun on the repository's exact CI matrix.
- No claim about abrupt process termination, power loss, filesystem crash consistency, sidecar replacement, or concurrent restore.
- No production implementation, timeout, checkpoint policy, or backup policy is changed by this research.

## WAL-only committed-data follow-up

A separate local experiment held the source connection open in WAL mode with automatic checkpointing disabled. After checkpointing one row, it committed a second row and copied only the main database file while the WAL remained live. The raw main-file copy contained only the checkpointed row; Python's SQLite online backup contained both committed rows and passed `integrity_check`. This was repeated four times on the local Linux/SQLite 3.46.1 runtime. The result demonstrates why copying only the main `.db` file is not a valid live-WAL backup strategy. The regression test is POSIX-gated because copying an open database file has platform-specific sharing semantics.

A further non-crash experiment observed that the destination connection inherited WAL journal mode in this runtime, created destination `-wal` / `-shm` files while open, and removed those sidecars after clean close; reopening the database returned the expected rows and `integrity_check=ok`. This is not a crash-durability claim. Abrupt termination, fsync ordering, power-loss behavior, and recovery after partially materialized sidecars remain untested and must not be inferred from clean-close behavior.
