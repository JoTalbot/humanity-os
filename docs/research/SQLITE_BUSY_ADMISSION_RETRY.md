# SQLite writer-admission retry policy — research prototype

## Question

Can a narrowly scoped, bounded retry around `BEGIN IMMEDIATE` handle writer-slot contention without accidentally retrying stale-snapshot writes or unrelated SQLite failures?

## Prototype

`research_prototypes/sqlite_busy_admission.py` implements a research-only helper that:

- retries only the exact machine-readable `SQLITE_BUSY` result from `BEGIN IMMEDIATE`;
- uses a maximum-attempt count, monotonic elapsed-time budget, and capped exponential delay;
- rejects malformed timing/attempt settings;
- propagates `SQLITE_BUSY_SNAPSHOT`, `SQLITE_LOCKED`, generic `OperationalError`, and other failures unchanged;
- returns the number of admission attempts for observability.

The deadline bounds time between calls. It cannot interrupt a single `connection.execute()` blocked by SQLite's own busy timeout. A caller must account for that connection-level timeout in its end-to-end budget; `timeout=0` is appropriate when the outer policy must own the wait.

## Transaction boundary

This helper is intentionally limited to acquiring a writer slot before reads. It is not a general statement retry wrapper.

- `SQLITE_BUSY` from `BEGIN IMMEDIATE`: no read snapshot has been consumed by this transaction; bounded admission retry can be considered.
- `SQLITE_BUSY_SNAPSHOT` while promoting a deferred read transaction: roll back the entire transaction, reread state, recompute the decision, and retry the whole unit of work. Repeating the failed statement against the same snapshot is not recovery.
- `SQLITE_LOCKED`, I/O errors, corruption errors, and generic operational failures are not classified as retryable by this prototype.

The helper does not perform the business operation after admission. Callers remain responsible for transaction rollback, idempotency, authorization revalidation, and keeping external work outside the writer transaction.

## Validation design

`tests/test_sqlite_busy_admission.py` covers exact extended-code classification, capped backoff, deadline and attempt limits, invalid policy values, and a real two-connection WAL contention case in which the owner releases the writer slot while the contender retries.

Run:

```sh
pytest -q tests/test_sqlite_busy_admission.py
python benchmarks/probe_sqlite_busy_admission.py
```

## Limits and disposition

This is an isolated crash/concurrency research prototype. It is not wired into production connection factories and does not establish a repository-wide retry policy. It does not guarantee fairness, cancellation, cross-process scheduling bounds, or an end-to-end deadline when SQLite's internal busy timeout is nonzero. Before any production adoption, add caller-specific metrics, cancellation semantics, transaction-level integration tests, and an explicit idempotency/revalidation review.

No production source, schema, dependency, SQLite pragma, or default is changed.

## References

- [SQLite Isolation](https://sqlite.org/isolation.html)
- [SQLite Transactions](https://www.sqlite.org/lang_transaction.html)
- [SQLite Write-Ahead Logging](https://www.sqlite.org/wal.html)
- [Python sqlite3 transaction control](https://docs.python.org/3/library/sqlite3.html#transaction-control)
