# Outbox claim/revocation: SQLite linearization experiment

Status: research-only concurrency prototype. It is not the application's Outbox store, a production authorization mechanism, or permission to enable dispatch.

## Research question

Does a single durable serialization point make the claim-versus-revocation race fail closed, while preserving the unavoidable in-flight ambiguity?

The preceding capability lifecycle note specifies two valid serialized orders but uses an in-memory finite-state model. This experiment moves that narrow question into SQLite transactions with independent connections and separate processes.

## Model

The disposable schema contains one capability row, one pending operation, an attempt table, and an append-only event table. Both operations acquire a SQLite write reservation with BEGIN IMMEDIATE:

- Claim reads capability and operation state inside the write transaction. If active and pending, it creates exactly one attempt and changes the operation to claimed.
- Revocation atomically disables an active capability and increments its monotonic sequence once. Repeated revocation is idempotent: it does not advance the sequence or duplicate the transition event. If the operation was already claimed, the first revocation changes it to unknown; otherwise it leaves the operation pending.
- The network call is deliberately absent. Unknown means the remote effect may have started; it must not be replayed automatically.

The contention probe launches two independent processes with independent SQLite connections against the same temporary database. Either transaction may serialize first. The accepted end states are deliberately narrow:

| Winner | Final capability | Operation | Attempts | Events |
| --- | --- | --- | ---: | --- |
| Revocation | inactive, sequence 1 | pending | 0 | revoked |
| Claim | inactive, sequence 1 | unknown | 1 | claimed + revoked |

Any other state, including claimed after revocation, more than one attempt, or a successful claim result with no attempt, fails the probe.

## Process and result-transport lifecycle

Every started child is tracked by its Process object. The contention round uses try/finally around process startup, result collection, state assertions, and joins. The finalizer sends terminate to every live child, waits for a bounded grace period, escalates survivors with kill, and performs a bounded final join before closing every per-worker pipe endpoint. Each child receives its own one-way pipe, so no two workers write concurrently to the same endpoint. This matters because Python documents that concurrent writes to the same pipe end can corrupt the message stream. Pipes are used instead of `multiprocessing.Queue`: the latter has a feeder thread whose `join_thread()` has no timeout, so it cannot provide a bounded cleanup guarantee. See the [Python multiprocessing documentation](https://docs.python.org/3.11/library/multiprocessing.html#pipes-and-queues). Cleanup attempts are isolated per child: a TERM, liveness-check, join, or kill error is recorded without skipping cleanup of sibling workers. The finalizer reports aggregated cleanup failure after all possible process and queue cleanup steps have been attempted. A POSIX regression installs SIGTERM ignore in both children, confirms the normal join path fails, and verifies the escalation returns the active-child PID set to baseline. Cleanup also runs after result timeout, partial startup, non-zero worker exit, SQLite errors, and assertion failures. Synthetic regressions inject a TERM failure, a first-join failure while a worker is still alive, and a transient first-join failure after a worker has already exited. They verify sibling cleanup, escalation when needed, a second bounded reap attempt for an already-dead child, and closure of both pipe endpoints. If a child remains alive even after kill and the final bounded join, cleanup raises an explicit error rather than silently claiming success.

A separate pipe pair is created for each worker in every contention round and is never reused after exceptional cleanup. Each worker writes one small diagnostic tuple to its private send endpoint; the parent polls each receive endpoint with a finite timeout and reads its complete message. There is no shared writer endpoint and no queue feeder thread to leak or join indefinitely. On exceptional cleanup, unread diagnostic messages are discarded by closing all round-local pipe endpoints. Do not copy this finalizer unchanged for a shared/reusable queue or a worker whose result must be durably delivered. The probe workers do not spawn descendants; `Process.terminate()` and `Process.kill()` do not provide process-tree cleanup, so any future descendant-spawning probe needs explicit process-group or child supervision. See the [Python multiprocessing process documentation](https://docs.python.org/3/library/multiprocessing.html#process-and-exceptions).

The timeout and worker-exit regressions pass deterministic child targets through the explicit `contender` argument to `run_contention()`; this avoids mutating the dictionary returned by `runpy.run_path()`, which is not a reliable way to replace the function's execution globals. The result transport uses one `multiprocessing.Pipe(duplex=False)` per worker, with `poll(timeout)` and `recv()` rather than an unbounded queue feeder join. The tests use a short result timeout and verify that the active-child PID set returns to its pre-test value. The SIGTERM-ignore regression verifies escalation to kill on POSIX. These tests validate local process cleanup only; they do not prove behavior under every OS shutdown or an uninterruptible kernel wait.

## Running

Run python benchmarks/probe_outbox_sqlite_linearization.py --rounds 12 from the repository root. The focused pytest adapter covers both deterministic transaction orders, three process-contention rounds, repeated-revocation idempotency, and cleanup after a forced result timeout, a stalled worker exit, and SIGTERM-ignore escalation.

## Interpretation and limitations

This demonstrates a property of the prototype's SQLite transaction arrangement, not of humanity-os production code. It does not import or exercise a production Outbox store, worker, scheduler, lease/recovery path, event publisher, adapter, provider, credentials, or HTTP request. It does not prove that a future implementation uses the same transaction boundary or that a check/send race can be eliminated.

The process race validates only one operation and one capability in a temporary local SQLite database. It does not cover multiple operations, multiple capabilities, account/region scope, evidence/approval revisions, clock expiry, crash injection between commit and network send, WAL checkpointing, filesystem failures, database lock exhaustion, or cross-host access. It is not a load benchmark and yields no throughput/latency or production capacity claim.

Before production adoption, the real Outbox store must implement claim and revocation under one durable serialization protocol, persist attempt identity and authorization revision atomically, fence all later retries, and pass the full real-store acceptance matrix in OUTBOX_CAPABILITY_REVOCATION_AND_EVIDENCE_LIFECYCLE.md. Provider sandbox acceptance and independent security review remain separate gates.

No production code/schema, API, dependency, workflow, credential, provider call, runtime, deployment, release, or main change is included.


## Test harness correction (2026-12-25)

The first exact-head CI run after reconciliation exposed three failing cleanup regressions (567 passed, 3 failed). The failures shared one test-fixture defect: tests assigned a replacement `_contender` into the mapping returned by `runpy.run_path()`, but `run_contention()` resolved its global name from the function's original execution namespace. The real worker therefore ran instead of the stalled test worker. The probe now accepts an optional `contender` callable and passes it directly as the process target; each cleanup regression supplies its deterministic child explicitly. This corrects the test injection boundary, not the SQLite state machine or production code. Exact-head CI after this correction is required before claiming the regressions pass.
