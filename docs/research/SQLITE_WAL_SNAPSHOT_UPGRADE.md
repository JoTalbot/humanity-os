# SQLite WAL stale-snapshot upgrade and writer admission

## Research question

What happens when a connection reads from a WAL snapshot, another connection commits a write, and the first connection then attempts to upgrade its stale read transaction? How does acquiring the writer slot up front with `BEGIN IMMEDIATE` change the contention boundary?

## Method

The standard-library probe uses two independent connections to a temporary WAL database and sets a zero-millisecond busy timeout so lock outcomes are observed rather than hidden by waiting.

It runs two cases:

1. **Deferred read then stale upgrade:** connection A begins a deferred transaction and reads the counter. Connection B commits an increment. A then attempts its own increment using the old snapshot. The probe captures Python sqlite3's extended error code/name, rolls A back, starts a fresh transaction, rereads, and retries.
2. **Immediate writer admission:** A obtains the writer slot with `BEGIN IMMEDIATE` before reading. B's competing `BEGIN IMMEDIATE` is rejected while A owns the slot. A commits; B then acquires the slot, reads the new value, and commits its increment.

Run:

```sh
python benchmarks/probe_sqlite_wal_snapshot_upgrade.py
pytest -q tests/test_sqlite_wal_snapshot_upgrade.py
```

## Observation

On the local Python sqlite3 / SQLite 3.46.1 runtime:

| Scenario | Observed result |
| --- | --- |
| Deferred read transaction upgraded after a competing commit | `SQLITE_BUSY_SNAPSHOT` (extended code 517) |
| Retry after rollback and fresh read transaction | succeeds; final counter is 2 |
| Competing `BEGIN IMMEDIATE` while another writer owns the slot | `SQLITE_BUSY` (code 5) |
| Second writer after first writer commits | succeeds against the new value; final counter is 2 |

The two errors represent different retry boundaries. `SQLITE_BUSY_SNAPSHOT` means the transaction's read snapshot cannot be promoted; retrying the same write inside that transaction cannot make the snapshot current. The transaction must be rolled back and restarted. `SQLITE_BUSY` on `BEGIN IMMEDIATE` is an admission conflict before the transaction has read a snapshot; a bounded retry of writer admission can be appropriate.

## Engineering implications

- For a transaction known to perform read-modify-write, `BEGIN IMMEDIATE` moves writer contention to transaction admission and avoids doing reads against a snapshot that may later be impossible to promote.
- Do not apply `BEGIN IMMEDIATE` indiscriminately to read-only or long-running work: it reserves the single writer slot earlier and can increase writer queueing.
- On `SQLITE_BUSY_SNAPSHOT`, roll back the whole transaction and recompute from a fresh snapshot. Do not retry only the failed UPDATE or continue using stale derived values.
- Distinguish extended error codes when designing retry policy. Treating every `SQLITE_BUSY*` as the same retryable statement error can preserve stale decisions or create retry loops.
- The probe is a mechanism demonstration. It does not audit HUMANITY OS transaction boundaries or justify changing application transaction modes.

## Limits

This is a deterministic two-connection local probe, not a production concurrency benchmark. It does not measure contention distributions, busy-handler backoff, multi-process scheduling, filesystem effects, or application-level idempotency. The exact error-name availability depends on the Python/SQLite runtime, though the numeric extended code is reported where exposed. No production code, schema, dependency, or SQLite setting is changed.

## References

- [SQLite Isolation](https://sqlite.org/isolation.html) — WAL snapshot isolation, stale read-to-write upgrade failure, and `BEGIN IMMEDIATE`.
- [SQLite Write-Ahead Logging](https://www.sqlite.org/wal.html) — one-writer concurrency model and WAL behavior.
- [SQLite Transactions](https://www.sqlite.org/lang_transaction.html) — read/write transaction upgrade semantics.
