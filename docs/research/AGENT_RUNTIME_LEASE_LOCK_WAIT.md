# Agent Runtime lease TTL under SQLite writer-lock contention

## Question

Does AgentRuntimeStore.owned_lease_transaction() start its lease renewal
window after it owns SQLite's writer lock, or before waiting for that lock?

## Source inspection

In src/humanity_os/agent_runtime.py, the method computes renewed_at and
lease_expires_at before executing BEGIN IMMEDIATE. SQLite can block that
statement while another connection owns the writer lock. The subsequent UPDATE
therefore stores an expiry based on a timestamp captured before the wait.

This differs from the capacity-lease research invariant established in
PR #1456: calculate TTL timestamps only after the write lock has been acquired.

## Reproduction

Run from a repository checkout:

    python benchmarks/probe_agent_runtime_lease_lock_wait.py

The probe imports and invokes the actual AgentRuntimeStore implementation.
It creates a short-lived run, holds a competing BEGIN IMMEDIATE transaction,
and observes the exact point at which the production method attempts its own
writer lock. After a controlled 400 ms wait, it releases the lock and measures
the persisted lease expiry relative to lock acquisition.

The probe expects to observe that the renewal window has already consumed
most of the lock wait. It does not change production code.

## Interpretation

- The lease renewal timestamp is captured before lock acquisition.
- Time spent waiting for SQLite's writer lock is deducted from the renewed TTL.
- A sufficiently long wait can leave little lease time immediately after the
  transaction starts, increasing the chance that a subsequent completion
  check rejects the operation.
- The existing finish_run() expiry check remains a fail-closed boundary:
  this observation alone does not demonstrate stale result acceptance,
  unauthorized completion, or a committed side effect after lease loss.
- In the current memory.propose call path, the side effect and
  finish_run(connection=...) share the transaction; a failed completion
  raises and the connection context rolls the transaction back.

## Research recommendation

Move the _timestamp(), timestamp, and lease_expires_at calculations inside
owned_lease_transaction(), immediately after successful BEGIN IMMEDIATE.
Keep the ownership/expiry UPDATE and caller side effect in the same transaction.
Add a deterministic regression that holds a writer lock across a known interval
and asserts the renewed expiry is measured from lock acquisition, not from the
pre-wait timestamp.

This is a research finding and proposed follow-up, not a production fix.
Agent 5 does not modify runtime code or merge.

## Evidence limits

- The committed probe invokes the production method but is not yet executed
  from the exact branch checkout in this research round.
- The local SQL-equivalent timing reproduction showed that a 350 ms writer
  lock wait deducted approximately 434 ms from a 1 s renewal window in one
  run; this validates the timing mechanism, not the production method.
- One process with independent SQLite connections; no WAL mode, network
  filesystem, multi-host, crash, provider API, or end-to-end application load.
- No repository pytest, Ruff, package build, or exact-head GitHub Actions
  success is claimed.
