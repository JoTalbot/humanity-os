# Whole-transaction restart after SQLite WAL snapshot invalidation

## Research question

When a deferred WAL transaction reads a snapshot, another connection commits, and the first transaction then attempts a write, can a narrowly scoped helper recover safely by rolling back and replaying the complete database operation against a fresh snapshot?

## Prototype

`research_prototypes/sqlite_transaction_restart.py` provides a research-only transaction runner. It:

- starts a fresh deferred transaction for each attempt;
- runs the callback and commits it as one unit;
- catches only the exact extended `SQLITE_BUSY_SNAPSHOT` result (517);
- rolls back the active transaction before retrying the callback;
- rereads and recomputes on each invocation;
- bounds attempts and inter-attempt delay using a monotonic deadline;
- propagates ordinary `SQLITE_BUSY`, `SQLITE_LOCKED`, generic errors, and failures after transaction state has already ended.

The callback must not issue transaction-control statements. It must be database-only and safe to replay: no network calls, message publication, file writes, user-visible side effects, or irreversible work. Authorization, version checks, and all decisions derived from database state must be recomputed inside each attempt. External effects belong after the successful commit, ideally through an outbox or another idempotent handoff.

## Reproduction

Run:

```sh
pytest -q tests/test_sqlite_transaction_restart.py
python benchmarks/probe_sqlite_transaction_restart.py
```

The deterministic WAL regression creates two independent connections. The first attempt reads value 0; the writer commits value 1; the stale transaction then fails with `SQLITE_BUSY_SNAPSHOT`. The runner rolls it back and invokes the callback again. The second attempt reads 1, commits its increment, and leaves the final counter at 2. The callback's observed values are therefore `[0, 1]`, not `[0, 0]`.

## Retry boundary

| SQLite result | Prototype behavior | Reason |
| --- | --- | --- |
| `SQLITE_BUSY_SNAPSHOT` inside an active transaction | Roll back and replay whole callback | The read snapshot cannot be promoted; all reads and derived decisions must be refreshed. |
| `SQLITE_BUSY` | Propagate | This is a different contention boundary, such as writer admission; see the separate bounded `BEGIN IMMEDIATE` prototype. |
| `SQLITE_LOCKED` or generic `OperationalError` | Propagate | The helper cannot safely infer that replay is the right recovery. |

The deadline bounds time between attempts, not time spent inside a SQLite call. A connection-level busy timeout can therefore extend wall-clock duration beyond the helper's deadline.

## Limitations and disposition

This model demonstrates a transaction boundary, not a production retry policy. It does not establish callback purity, business idempotency, authorization correctness, cancellation, fairness, cross-process scheduling bounds, or a repository-wide transaction contract. It is not wired into application/runtime code and does not alter schema, dependencies, SQLite pragmas, or connection defaults. Before production adoption, every caller would need an explicit replay-safety review and integration tests for its real transaction semantics.

## References

- [SQLite Isolation](https://sqlite.org/isolation.html)
- [SQLite Transactions](https://www.sqlite.org/lang_transaction.html)
- [SQLite Write-Ahead Logging](https://www.sqlite.org/wal.html)
- [Python sqlite3 transaction control](https://docs.python.org/3/library/sqlite3.html#transaction-control)
