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

## Running

Run python benchmarks/probe_outbox_sqlite_linearization.py --rounds 12 from the repository root. The focused pytest adapter runs both deterministic orderings, three process-contention rounds, and repeated-revocation idempotency in both the revoke-first and claim-then-revoke terminal states.

## Interpretation and limitations

This demonstrates a property of the prototype's SQLite transaction arrangement, not of humanity-os production code. It does not import or exercise a production Outbox store, worker, scheduler, lease/recovery path, event publisher, adapter, provider, credentials, or HTTP request. It does not prove that a future implementation uses the same transaction boundary or that a check/send race can be eliminated.

The deterministic tests verify repeated revocation is idempotent both before any claim and after a claim has become unknown; the sequence and event snapshot remain unchanged in both states. The process race repeats revocation after the claim-first terminal state and verifies that no duplicate event or sequence increment appears. The process race validates only one operation and one capability in a temporary local SQLite database. It does not cover multiple operations, multiple capabilities, account/region scope, evidence/approval revisions, clock expiry, crash injection between commit and network send, WAL checkpointing, filesystem failures, database lock exhaustion, or cross-host access. It is not a load benchmark and yields no throughput/latency or production capacity claim.

Before production adoption, the real Outbox store must implement claim and revocation under one durable serialization protocol, persist attempt identity and authorization revision atomically, fence all later retries, and pass the full real-store acceptance matrix in OUTBOX_CAPABILITY_REVOCATION_AND_EVIDENCE_LIFECYCLE.md. Provider sandbox acceptance and independent security review remain separate gates.

No production code/schema, API, dependency, workflow, credential, provider call, runtime, deployment, release, or main change is included.
