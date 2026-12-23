# Stale lease completion fencing: research probe

## Question

Does a lease token protect a system if it is checked only when releasing a lease, but not when a worker commits the result of the operation it performed?

## Probe

Run:

    python benchmarks/probe_stale_lease_completion_fencing.py

The deterministic SQLite scenario models worker-old acquiring token 1, its lease expiring, worker-new acquiring token 2 and committing a result, then worker-old returning late.

Expected observations:

- Without a fencing check at the result-write boundary, the late worker-old write is accepted and overwrites worker-new's result.
- With an atomic check that the stored owner, token, and expiry still match, the stale write is rejected and worker-new's result remains authoritative.

## Architectural finding

Lease expiry and owner/token-safe release protect lease bookkeeping. They do not, by themselves, prevent a stale worker from applying a side effect after a replacement worker has acquired the slot. Fencing must be enforced by the resource that accepts the side effect, in the same transaction as that side effect. A token that is merely generated or checked by the lease coordinator is not sufficient.

For a HUMANITY OS provider workflow, the relevant commit boundary must be identified before adoption: local result persistence, job-state transition, outbox acknowledgement, or an external provider/API. External systems need to understand and reject stale fencing tokens, or the application must use an idempotency/conditional-write protocol they actually enforce.

## Evidence limits

- Synthetic, single-process SQLite model with an injected logical clock.
- No HUMANITY OS runtime, ModelGateway, real provider request, worker crash, concurrent process, network partition, multi-host database, or external side effect was exercised.
- This demonstrates a design invariant, not a confirmed production defect or production-ready implementation.
- No production code, schema, API, auth/ACL, dependencies, CI workflows, or provider defaults are changed.

## Adoption checklist

1. Identify every side-effect commit boundary for a leased operation.
2. Carry resource identifier and fencing token through the work item to that boundary.
3. Compare against the currently authoritative token atomically with the write.
4. Reject stale tokens without partial state mutation.
5. Add an integration test in the real storage/adapter layer, including a late completion after reassignment.
6. For external providers, document the exact idempotency/conditional-write semantics; do not assume local fencing can revoke a request already in flight.
