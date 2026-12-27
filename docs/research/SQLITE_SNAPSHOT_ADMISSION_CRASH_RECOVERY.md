# SQLite snapshot admission: process-crash recovery probe

## Question

The TTL-bucket prototype already has trigger-induced SQL-error tests proving that Python exception handling rolls back reservation and aggregate writes. Those tests do not prove what happens when the process disappears without running Python cleanup or calling `Connection.rollback()`.

This probe adds a separate process-death boundary: terminate a child interpreter from inside a SQLite trigger while a write transaction is in flight, then reopen the database in a fresh process/connection and compare the durable ledger with its exact pre-operation state.

## Probe

`tests/test_sqlite_expiry_bucket_crash_recovery.py` runs the three subprocess cases against temporary file-backed databases in both SQLite DELETE and WAL journal modes (six crash/reopen combinations):

1. **Reserve:** the reservation row and logical-clock advance have been issued; a trigger terminates the process before the primary aggregate bucket insert completes.
2. **Release:** the reservation deletion has been issued; a trigger terminates the process before the primary bucket decrement completes.
3. **Expiry cleanup:** the expired reservation deletion has been issued; a trigger terminates the process before the primary expired-bucket deletion completes.

The child registers a test-only SQLite scalar function that calls `os._exit(73)`. This bypasses Python exception handling, context-manager cleanup, and explicit rollback. The parent requires that exact exit code, reopens the database, and compares reservation rows, primary buckets, shadow/guard buckets, and the logical clock with the pre-crash snapshot.

Expected recovery contract: each operation is one SQLite transaction, so after process death the reopened database exposes either the complete pre-operation state or the complete committed post-operation state. In these injection points, the transaction has not reached commit; therefore the expected state is the complete pre-operation snapshot. The expiry case then retries the sweep normally and checks that the reservation and both bucket ledgers are reclaimed together.

## What this establishes—and what it does not

- It exercises abrupt **process termination** during an uncommitted transaction, rather than only a raised SQL exception.
- It checks that reservation membership, primary aggregates, guard aggregates, and logical clock do not become partially committed.
- It exercises SQLite's normal reopen/recovery path on a temporary local file-backed database in both rollback-journal (DELETE) and write-ahead-log (WAL) modes. The test does not change or claim a production synchronous durability policy.
- It does **not** simulate kernel panic, power loss, storage-controller write-cache behavior, filesystem bugs, disk-full conditions, torn sectors, backup/restore, WAL checkpoint interruption, or network filesystems.
- It does not establish production durability settings. A production design must explicitly choose and validate journal mode, `synchronous` policy, filesystem/storage guarantees, backup strategy, and recovery/health checks on the target deployment platform.
- It is not a multi-process throughput or multi-host coordination benchmark. The probe uses a subprocess only to create a deterministic crash boundary.

## Validation status

The test is committed as a research probe. It must run on the exact final PR head under the repository's normal pytest/CI workflow before its behavior is treated as validated. No production source, schema, API, ACL, or runtime integration is proposed by this experiment.
