# SQLite online-backup cancellation via progress callback

## Question

If a Python `sqlite3.Connection.backup()` progress callback raises an
exception, does the exception always mean the destination is incomplete, and
what can callers safely infer about the destination file left behind?

## Method

The standard-library probe creates a WAL-mode source database with 3,000
rows, each containing a 1,024-byte payload. It starts an online backup with
`pages=1`. The progress callback records `(status, remaining, total)` and
raises a dedicated exception on the first callback for which
`remaining > 0`. The destination connection is closed after the exception,
then reopened for an integrity check and a query against the expected table.

Regression coverage also raises from the terminal callback when SQLite
reports `SQLITE_DONE`, then closes and reopens the destination to verify
whether the completed snapshot was committed. An uninterrupted control case
checks the same API without cancellation. Tests assert semantic completeness
(expected table and row count), not file size or an exact progress sequence.

Run:

```sh
python benchmarks/probe_sqlite_backup_callback_abort.py
pytest -q tests/test_sqlite_backup_callback_abort.py
```

## Local observation

On the available Python runtime with SQLite 3.46.1:

- The first nonterminal progress callback reported `remaining=1003` of
  `total=1004` pages, then raised the cancellation exception.
- The exception propagated to the caller. After closing and reopening the
  destination, `PRAGMA integrity_check` returned `ok`, but the expected
  `records` table was absent.
- The interrupted empty staging file was zero bytes in this run.
- In a separate run with a pre-existing destination, exceptions from
  nonterminal callbacks left the old destination table and row intact; the
  attempted replacement was not partially published.
- When the callback raised only after receiving terminal status
  `SQLITE_DONE` with `remaining=0`, the exception still propagated, but
  after close/reopen the destination contained the complete 250-row snapshot
  and passed `integrity_check`.
- The uninterrupted control copied all 250 rows and passed
  `integrity_check`.

Exact page counts and physical file sizes are implementation- and
workload-dependent. The important distinction is callback timing: a
nonterminal exception interrupts the backup, while an exception raised by
the terminal completion notification can occur after the snapshot has been
committed.

## Interpretation

- Do not classify every callback exception as proof of an incomplete
  destination. Record the callback's last `status` and `remaining` values.
- A callback exception before terminal `SQLITE_DONE` means the backup call
  did not complete. Keep the staging target unpublished and discard or
  quarantine it under the application's established ownership/locking
  protocol.
- An exception raised by a callback invoked with `SQLITE_DONE` and
  `remaining == 0` may be post-completion. The exception still propagates;
  independently reopen and verify the intended schema, logical contents,
  and application-level invariants before considering publication.
- Do not infer logical completeness from file existence, successful reopen,
  or `PRAGMA integrity_check` alone. That pragma checks structural
  consistency of the pages present, not whether the intended snapshot was
  copied.
- Keep the destination under a unique staging name until the backup outcome
  and application-level verification are resolved.

This is mechanism-level guidance, not a production backup implementation or
a claim about atomic publication, crash durability, or cleanup safety.

## Limits

- One local Linux runtime and SQLite 3.46.1; no cross-version matrix.
- Synthetic table and payload sizes; no production store schema or workload.
- No process kill, power loss, disk-full, filesystem fault, concurrent writer,
  or sidecar-cleanup race is tested here.
- The test deliberately raises from callbacks; it does not define recovery
  semantics for retrying into the same destination connection or file.
- No production code, schema, SQLite pragma, backup policy, or runtime default
  is changed.

## References

- SQLite Online Backup API: https://www.sqlite.org/backup.html
- Python `sqlite3.Connection.backup()` and progress callback:
  https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.backup
