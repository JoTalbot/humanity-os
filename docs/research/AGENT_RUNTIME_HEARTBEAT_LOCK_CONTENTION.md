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

## Reproduction command

```bash
python benchmarks/probe_agent_runtime_heartbeat_lock_contention.py --repeats 5
```

Research only. No production runtime, tests, dependencies, API/schema, auth/ACL, or CI workflows changed.
