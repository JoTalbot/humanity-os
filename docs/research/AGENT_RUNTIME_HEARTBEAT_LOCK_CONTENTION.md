# Agent Runtime heartbeat renewal under SQLite writer contention

## Question

Can `AgentRuntimeStore.renew_run_lease()` report a successful heartbeat after the lease has already expired while its SQLite UPDATE waits for a writer lock?

## Current-main source observations

Source inspected on the batch base `d11be70fd96d98cc0ee0e61a13018a4dac45b7ad`:

- `AgentRuntimeStore._connect()` opens SQLite connections with `timeout=10`.
- `heartbeat_interval_seconds` is `max(0.01, lease_duration_seconds / 3)`.
- `renew_run_lease()` captures `renewed_at`, the comparison timestamp, and the new expiry before opening the connection and executing its UPDATE.
- The UPDATE checks `lease_expires_at > timestamp`, but SQLite may wait for the writer lock before evaluating it.
- The heartbeat thread treats a returned `renew_run_lease()` call as success; only `AgentRunLeaseLost` or `sqlite3.Error` marks heartbeat loss.

This is distinct from the previously researched `owned_lease_transaction()` lock-wait issue (PR #1482): the ordinary heartbeat UPDATE has the same pre-lock timestamp shape.

## Reproduction

The checked-in probe creates a temporary SQLite database with one lease row, holds a competing `BEGIN IMMEDIATE` transaction, then starts a heartbeat-shaped UPDATE. It compares:

1. **Current-shaped:** capture timestamp before the contended UPDATE.
2. **Lock-first control:** acquire `BEGIN IMMEDIATE` first, then capture timestamp and attempt renewal.

Default run: 1-second lease, SQLite timeout 5 seconds, writer lock durations 0.2 / 0.8 / 1.35 seconds, 5 repeats per condition.

Observed in this environment (Python 3.13, local temporary SQLite file):

| Writer lock | Current-shaped median remaining TTL | Current-shaped expired on return | Lock-first median remaining TTL | Lock-first expired on return |
|---:|---:|---:|---:|---:|
| 0.2 s | 0.765 s | 0/5 | 0.996 s | 0/5 |
| 0.8 s | 0.162 s | 0/5 | 0.994 s | 0/5 |
| 1.35 s | -0.438 s | 5/5 | lease rejected (0/5 UPDATE rows) | 5/5 |

At 1.35 seconds, the current-shaped UPDATE reports rowcount 1 although the newly written expiry is already about 0.44 seconds in the past when the call returns. The lock-first control waits for the lock, then compares against current time and rejects the already-expired lease (rowcount 0). Its expired-on-return flag refers to the unchanged original lease, not a successful renewal.

## Interpretation and limits

- This is a deterministic SQL-shape reproduction, not execution of the repository's imported `AgentRuntimeStore` method.
- It establishes a potential false-success heartbeat signal under writer contention, not stale result acceptance or a demonstrated production incident.
- `finish_run()` separately checks lease expiry, so this probe does not show that an expired worker can commit a result.
- Potential impact is availability and wasted work: a worker may continue after a heartbeat call that returned successfully even though its lease expiry is already past; a later finish/recovery path must still arbitrate ownership.
- No WAL, multi-process application load, filesystem variance, crash recovery, provider call, or end-to-end Agent Runtime execution was measured.
- The lock-first control is a semantic comparison, not a production patch recommendation. A real fix must consider lock wait deadlines, heartbeat cancellation, and the lease-expiry check after acquiring the write lock.

## Runtime impact and commit-boundary check

The production call path adds an important distinction to the SQL-shape result:

- `AgentRuntimeStore._connect()` uses a 10-second SQLite busy timeout, while the default lease is 60 seconds and the heartbeat interval is 20 seconds.
- `renew_run_lease()` captures its timestamp before opening the connection and issuing the contended UPDATE. A successful row count therefore means only that the predicate passed using the pre-wait timestamp; it does not prove the lease was live when the call returned.
- The heartbeat thread treats a normal return as success. It sets `heartbeat_lost` only after `AgentRunLeaseLost` or `sqlite3.Error`, so this false-success case does not stop the invocation immediately.
- The normal read-only tool paths still call `finish_run()` after stopping the heartbeat. `finish_run()` compares the stored expiry against a fresh completion timestamp, so an expired lease is rejected at the final commit boundary.
- The `memory.propose` path writes its proposal and finishes the run inside one transaction. If the lease has expired during the lock wait, the fresh timestamp in `finish_run()` rejects completion and the transaction rolls the proposal back. This is an important integrity safeguard.

Consequently, the demonstrated issue is primarily **late detection, wasted read-only work, and misleading heartbeat liveness**, not a demonstrated path to committing a result or memory proposal after lease expiry. The existing finalization guard must remain in place even if heartbeat renewal is corrected.

A production fix should acquire the SQLite write lock before sampling the renewal timestamp, then evaluate ownership/expiry using that post-lock timestamp. It should also bound lock acquisition by the remaining lease budget (rather than blindly inheriting the 10-second connection timeout), and make the heartbeat thread report a lost lease as soon as the bounded attempt fails. Revalidate with a multi-process test against the real `AgentRuntimeStore`, including: lock released before expiry, lock released after expiry, busy timeout shorter than remaining TTL, and a proposal rollback assertion. The synthetic probe alone is not sufficient to ship a runtime change.

## Reproduction command

```bash
python benchmarks/probe_agent_runtime_heartbeat_lock_contention.py --repeats 5
```

Research only. No production runtime, tests, dependencies, API/schema, auth/ACL, or CI workflows changed.
