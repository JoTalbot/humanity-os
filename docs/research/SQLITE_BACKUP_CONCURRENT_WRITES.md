# SQLite online backup during concurrent writes

## Question

What happens when a file-backed SQLite source is modified through a second connection while Python's `Connection.backup()` is copying it in small page batches?

## Reproduction

The focused test and probe create a WAL-mode database with hundreds of multi-page rows, start an online backup with `pages=1`, and commit a row update through a second connection from the progress callback. This places the write between backup steps without relying on thread scheduling or arbitrary sleeps.

Run:

```bash
pytest -q tests/test_sqlite_backup_concurrent_writes.py
python benchmarks/probe_sqlite_backup_concurrent_writes.py
```

## Observation

On the local Python `sqlite3` runtime linked to SQLite 3.46.1:

- The second connection's committed update appears in the completed destination.
- The progress callback's `remaining` count increases after the external write, indicating that SQLite restarted the page-copy sequence.
- The completed backup passes `PRAGMA integrity_check` and retains all 800 rows in the probe (500 in the focused test).

The callback sequence is therefore not necessarily monotonic. A progress UI that assumes `remaining` can only decrease may visibly move backwards; a percentage derived from a previous `total` can also be misleading after source growth or restart.

## Interpretation and operational consequences

SQLite documents that each backup step briefly read-locks the source, rather than holding a source read lock for the whole backup. A write through another connection/process can invalidate the in-progress copy; the next step restarts it. A write through the same source connection is a distinct case: SQLite updates the destination along with the source rather than restarting the copy.

The completed online backup is documented as a consistent, up-to-date snapshot. However, repeated external writes can repeatedly restart the operation, so sufficiently frequent writes may prevent it from completing. This is a liveness risk, not evidence that a successfully completed backup is internally inconsistent.

Practical guidance:

- Treat progress as advisory telemetry, not a monotonic completion guarantee.
- Do not estimate remaining wall-clock time from one callback's `remaining/total` values when writes are active.
- For high-write workloads, measure completion latency and consider a bounded write-quiescence window or an explicit retry/deadline policy at the application layer.
- Verify the finished artifact before publishing or rotating backups; this probe does not establish crash-durability or atomic publication semantics.

## Scope and limitations

This is a focused behavioral probe, not a throughput benchmark. It performs one deterministic second-connection write and does not quantify starvation thresholds, writer latency, filesystem durability, or cross-process behavior. The exact callback count and page counts depend on database layout and SQLite version; the test asserts the behavioral signal and final snapshot, not fixed counts.

This is research-only. It changes no production backup code, defaults, schema, or CLI behavior.

## References

- [SQLite Online Backup API](https://www.sqlite.org/backup.html) — source locking, restart behavior, same-handle exception, and starvation caveat.
- [SQLite C API: Online Backup](https://www.sqlite.org/capi3ref.html) — `sqlite3_backup_step()`, source modification and progress-state semantics.
- [Python `sqlite3.Connection.backup()`](https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.backup) — Python wrapper parameters and callback contract.
