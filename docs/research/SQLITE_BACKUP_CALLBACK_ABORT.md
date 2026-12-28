# SQLite online-backup cancellation via progress callback

## Question

If a Python `sqlite3.Connection.backup()` progress callback raises an
exception while pages remain, does the exception abort the operation, and
what can callers safely infer about the destination file left behind?

## Method

The standard-library probe creates a WAL-mode source database with 3,000
rows, each containing a 1,024-byte payload. It starts an online backup with
`pages=1`. The progress callback records `(status, remaining, total)` and
raises a dedicated exception on the first callback for which
`remaining > 0`. The destination connection is closed after the exception,
then reopened for an integrity check and a query against the expected table.

A complete-backup control case runs the same API without cancellation.
The test asserts semantic completeness (expected table and row count), not
file size or an exact progress sequence.

Run:

```sh
python benchmarks/probe_sqlite_backup_callback_abort.py
pytest -q tests/test_sqlite_backup_callback_abort.py
```

## Local observation

On the available Python runtime with SQLite 3.46.1:

- The first progress callback reported `remaining=1003` of `total=1004`
  pages, then raised the cancellation exception.
- The exception propagated to the caller.
- After closing and reopening the destination, `PRAGMA integrity_check`
  returned `ok`, but the expected `records` table was absent.
- The interrupted staging file was zero bytes in this run.
- The uninterrupted control copied all 250 rows and passed
  `integrity_check`.

The exact page counts and physical file size are implementation- and
workload-dependent. The durable observation is that callback cancellation
does not yield a completed backup, even when a later integrity check reports
`ok`.

## Interpretation

- Treat any destination from an aborted `backup()` call as incomplete and
  ineligible for publication. Do not infer completion from file existence,
  successful reopen, or `PRAGMA integrity_check` alone.
- A callback exception is a cancellation signal for the current backup call;
  the exception should remain visible to the caller.
- Keep the destination under a unique staging name until backup returns
  normally and all application-level verification succeeds.
- On cancellation or any backup exception, close the destination handle and
  remove the staging database plus applicable SQLite sidecars under the
  application's established ownership/locking protocol.
- A successful integrity check is a structural consistency check of the
  pages currently present. It is not proof that the intended schema and
  complete logical snapshot were copied.

This is mechanism-level guidance, not a production backup implementation or
a claim about atomic publication, crash durability, or cleanup safety.

## Limits

- One local Linux runtime and SQLite 3.46.1; no cross-version matrix.
- Synthetic table and payload sizes; no production store schema or workload.
- No process kill, power loss, disk-full, filesystem fault, concurrent writer,
  or sidecar-cleanup race is tested here.
- The test deliberately aborts before completion. It does not define recovery
  semantics for retrying into the same destination connection or file.
- No production code, schema, SQLite pragma, backup policy, or runtime default
  is changed.

## References

- SQLite Online Backup API: https://www.sqlite.org/backup.html
- Python `sqlite3.Connection.backup()` and progress callback:
  https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.backup
