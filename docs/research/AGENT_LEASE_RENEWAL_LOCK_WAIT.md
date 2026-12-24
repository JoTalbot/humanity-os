# Agent Runtime lease renewal under SQLite writer contention

## Question

How much of a renewed lease remains after `renew_run_lease()` waits for SQLite's writer lock, and can the SQL operation report success after the newly persisted expiry has already passed?

## Source observation

On main HEAD `39e058b2c48d7efdcbaa90fce21a535f634e0f1c`, `AgentRuntimeStore.renew_run_lease()` computes `renewed_at` and `lease_expires_at` before opening the connection and executing its UPDATE. The connection uses SQLite's 10-second busy timeout. The UPDATE predicate compares the existing expiry to that pre-wait timestamp. Consequently, writer-lock wait consumes the newly assigned lease interval; if the wait exceeds the configured lease duration, the UPDATE can still match the old lease and persist an already-expired new expiry.

This is a source-level correctness/availability concern, not evidence of a production incident. The earlier `owned_lease_transaction()` investigation covers a related but distinct path; this probe isolates the heartbeat renewal UPDATE.

## Prototype

`benchmarks/probe_agent_lease_renewal_lock_wait.py` creates a temporary SQLite database, holds `BEGIN IMMEDIATE` on a competing connection, and runs the same timestamp-before-UPDATE pattern in a worker thread. It samples zero, short, near-lease, and over-lease lock waits and reports observed lock wait, UPDATE row count, and remaining persisted lease time.

Run:

```sh
python benchmarks/probe_agent_lease_renewal_lock_wait.py
```

## Interpretation and safety

The key metric is not whether UPDATE returned one affected row. It is the persisted expiry relative to the wall clock after the writer lock is acquired. A successful UPDATE with non-positive remaining lease time is a false sense of renewal: the next ownership check should reject the lease.

A possible production correction is to acquire the writer lock first and then compute the renewal timestamp and expiry, keeping the ownership predicate and update in the same transaction. That is a design candidate only; it needs focused tests for expiry boundaries, lock waits, recovery races, and side-effect transaction behavior before implementation. Do not change the lease policy or duration based on this synthetic probe.

## Evidence limits

- The script is an SQL-equivalent model and does not instantiate `AgentRuntimeStore`.
- One local SQLite database, one competing writer, and a small deterministic delay matrix.
- No WAL-mode, multi-process host, clock-step, crash-recovery, filesystem variance, or production traffic study.
- The benchmark is intended to expose the timing relationship, not produce an SLO or capacity estimate.
- Exact-head repository CI and independent review are pending.
