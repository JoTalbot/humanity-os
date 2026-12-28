# HUMANITY OS SQLite transaction-boundary survey

## Scope and method

This is a static survey of the current `main` source tree, focused on production
SQLite connection factories and explicit write-transaction boundaries. It
supplements the isolated WAL stale-snapshot probe; it is not a runtime trace or
a complete audit of every SQL statement.

Files inspected include `store.py`, `workspaces.py`, `memory.py`,
`schema.py`, `auth.py`, `enrollment.py`, `evidence.py`,
`claim_assessments.py`, `claim_graph.py`, `reasoning.py`,
`documents.py`, and `agent_runtime.py`. The source review also searched for
SQLite busy/error-code handling and shared retry helpers.

## Connection defaults observed

The inspected store `_connect()` factories consistently call
`sqlite3.connect(database_path, timeout=10)`, set `row_factory`, and enable
`PRAGMA foreign_keys = ON`. They do not set `isolation_level=None` or an
explicit `PRAGMA busy_timeout` in those factories. Therefore these paths use
Python sqlite3's default transaction-control behavior, with a ten-second
connection lock timeout; this is distinct from the standalone probes, many of
which deliberately use autocommit mode and explicitly set their timeout.

A `with connection:` block supplies commit/rollback behavior for a transaction
but is not itself a request to acquire the writer slot before the first read.
Where the invariant depends on a read/validate/write sequence, the production
code explicitly issues `BEGIN IMMEDIATE` before the reads.

## Production write paths already using BEGIN IMMEDIATE

The static search found explicit early writer admission in these production
areas:

| Module | Critical section / invariant visible in source |
|---|---|
| `auth.py` | Login-rate-limit bucket read/update; session revocation; password credential update |
| `claim_assessments.py` | Assessment plus authorship-registry validation and append |
| `claim_graph.py` | Dependency-cycle validation and relation insertion share one reserved writer transaction |
| `documents.py` | Document deletion's existence/scope checks and mutation |
| `enrollment.py` | Invitation create/consume/revoke and membership/capability mutations |
| `evidence.py` | Evidence assessment and authorship-registry validation |
| `reasoning.py` | Reasoning-run persistence with authorship validation |
| `schema.py` | Each schema migration and its migration-ledger write |
| `store.py` | Knowledge revision update, knowledge deletion, and decision persistence |
| `agent_runtime.py` | Startup/legacy schema migration, lease renewal, and expired-run recovery |

These are appropriate candidates for retaining explicit early writer
reservation because the code performs a state-dependent read/validation and a
mutation whose correctness depends on the same serialized boundary. In
particular, `claim_graph.py` documents the opposing-edge race that would
otherwise permit a dependency cycle, while `agent_runtime.py` uses the lock
to serialize schema migration and lease ownership transitions.

## Paths not shown to require an early writer reservation

The inspected `workspaces.py` and `memory.py` connection helpers do not
themselves issue `BEGIN IMMEDIATE`. This does not prove every operation in
those modules is read-only or that their existing transaction behavior is
wrong; it means this survey found no basis to blanket-convert their connection
or transaction policy. The same caution applies to other call sites not
explicitly listed above.

## Busy handling and retry boundary

No shared production retry helper or explicit inspection of
`sqlite_errorcode` / `SQLITE_BUSY_SNAPSHOT` surfaced in the searched
`src/humanity_os` paths. Busy-error classification and bounded retry loops
found in the repository are in benchmark/prototype code, not evidence of a
common production retry policy. The `retry_after` logic in `auth.py` is
application login throttling, not SQLite lock retry.

Consequently, this research does **not** recommend adding an automatic retry
around arbitrary production statements. If a future production path is shown
to encounter `SQLITE_BUSY_SNAPSHOT`, the safe retry boundary is the whole
transaction: roll back, reread current state, recompute the decision, and
retry within an explicit bounded policy. Retrying only the failed statement
inside the stale transaction is not a recovery. A plain `SQLITE_BUSY` while
trying `BEGIN IMMEDIATE` is a different admission conflict and can be handled
only with a bounded, observable wait/retry policy appropriate to that caller.

## Recommendations

1. Preserve the existing `BEGIN IMMEDIATE` boundaries for the listed
   read-check-write invariants; do not remove them as a blanket contention
   optimization.
2. Do not convert read-only operations, long scans, or connection factories
   wholesale to `BEGIN IMMEDIATE`: that would reserve SQLite's single writer
   slot earlier and may increase writer queueing.
3. Keep external/network work outside these write transactions. The survey
   found no reason to extend database writer ownership across remote calls.
4. If production retry behavior is added, classify SQLite extended error codes
   where available, make rollback/restart semantics explicit, cap attempts and
   elapsed time, and emit metrics for busy waits, retries, and terminal
   failures. Do not treat every `OperationalError` as a retryable lock.
5. Add a targeted regression against the actual store method before changing
   its transaction mode; the two-connection probe alone cannot establish the
   application's idempotency or authorization behavior.

## Limits

This is a static source survey, not a complete dynamic call-graph audit. It does
not measure production contention, establish which paths are exercised under
concurrent load, prove every transaction is short, or establish a production
incident involving `SQLITE_BUSY_SNAPSHOT`. No production source, schema,
dependency, SQLite pragma, or default was changed.

## References

- [SQLite Isolation](https://sqlite.org/isolation.html)
- [SQLite Transactions](https://www.sqlite.org/lang_transaction.html)
- [Python sqlite3 transaction control](https://docs.python.org/3/library/sqlite3.html#transaction-control)
