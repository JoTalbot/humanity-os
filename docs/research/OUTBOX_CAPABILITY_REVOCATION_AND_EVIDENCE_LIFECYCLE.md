# Outbox capability revocation and evidence lifecycle

Status: research-only control-plane contract and finite-state prototype. This is not a production authorization mechanism, provider verification, or permission to enable dispatch.

## Problem

The endpoint capability manifest currently validates a snapshot and computes a conservative retry horizon. That is necessary but insufficient for a long-lived adapter: evidence can expire, account/region configuration can drift, an approval can be revoked, or a provider can change its contract while an operation is claimed. A JSON record with `capability_state: enabled` must not become a permanent bearer authorization.

This note extends the manifest contract without changing its existing retry formula or enabling runtime behavior.

## Separate evidence, approval, and runtime authorization

Treat these as distinct records with independent lifetimes:

1. **Capability evidence revision**: immutable snapshot of provider, API version, exact endpoint, account/merchant, region, side-effect type, key semantics, retention lower bound, evidence references, verifier identity, and verification time.
2. **Owner approval revision**: immutable approval that names the exact capability-evidence revision (or content digest), exact account/region/endpoint scope, allowed side-effect type, and an explicit validity interval.
3. **Runtime authorization decision**: short-lived decision made immediately before each new dispatch claim. It succeeds only if the referenced evidence and approval are current, scope matches the actual runtime configuration, the capability is not revoked, and the operation is still eligible.

Never edit an old evidence or approval record in place. A changed provider contract, account, region, endpoint, key behavior, or retention guarantee creates a new evidence revision and requires a new approval. A rollback to an earlier provider configuration still requires revalidation; historical approval must not silently reactivate.

## Fail-closed freshness policy

A capability is eligible for a new claim only when all of these predicates hold:

- Evidence is immutable, structurally valid, and has a verifiable source reference.
- Evidence revision is not revoked and has not passed its explicit `valid_until`.
- Approval references the exact evidence revision/digest and exact runtime scope.
- Approval is active, not revoked, and within its validity interval.
- Runtime-resolved provider, API version, endpoint, account/merchant, region, and side-effect type exactly match the approved scope.
- The operation's persisted idempotency key/version and first-submission clock bound remain unchanged.
- The operation is pending and its parent execution/step is dispatch-eligible.
- The operation's retry deadline has not passed.

Missing expiry, unknown verifier, mismatched scope, stale evidence, missing approval, or uncertain clock state means **no new dispatch claim**. Do not infer validity from a non-empty URL or a mutable `enabled` string.

The manifest's current `verified_at` remains evidence metadata, not an authorization lease. Production use would need explicit schema versioning, stable record IDs/digests, `valid_until`, revocation sequence, approval ID, and an append-only audit trail. Those fields are proposed, not implemented by this research batch.

## Revocation semantics and the unavoidable in-flight boundary

Local storage cannot atomically revoke a permission and retract an HTTP request already sent to a remote provider. The contract must not promise that revocation prevents every side effect after the revocation timestamp.

| Serialized order | Required behavior |
| --- | --- |
| Revocation commits before claim | Claim is rejected; operation remains pending or is explicitly cancelled by its parent lifecycle. No request is sent. |
| Claim commits, then revocation commits before the worker's final send fence | Worker observes the durable revocation fence and cancels the claimed attempt. No HTTP request is sent. |
| Worker passes the final send fence, then revocation commits | The request may have started; operation becomes `unknown`; revoke future sends/retries; no blind replay. |
| Receiver committed, response arrives after revocation | Preserve the authenticated late result as reconciliation evidence; `unknown` may become `delivered` or definitive `failed`, but must never become retryable. |
| Evidence/approval expires while request is in flight | Treat like revocation for new sends; preserve the result of the already-authorized attempt. |

The critical distinction: **revocation fences future authorization; it does not rewrite history or prove that an in-flight remote effect did not happen.** The worker's final durable check narrows the race window but cannot close the check/send gap. A crash or revoke immediately after that check remains ambiguous.

A late result must be bound to the immutable operation ID, operation version, attempt ID, provider/account/region/endpoint scope, and original claim token or equivalent authenticated attempt identity. It may reconcile the same attempt only. It must not create a new attempt, rotate the idempotency key, or make an expired capability eligible again.

## Transaction and concurrency requirements

A future real-store implementation must:

1. Resolve the current evidence revision, approval revision, revocation sequence, runtime scope, parent lifecycle, and operation state within one serialized write transaction before creating a claim.
2. Persist the exact authorization revision IDs/digests and attempt ID alongside the claim. Do not persist only a boolean `authorized=true`.
3. Make revocation monotonic and append-only. The revocation sequence must be checked by every claim transaction; stale workers cannot claim against an older snapshot.
4. On revocation, block new claims atomically. Claimed-but-not-sent work must be stopped by the worker's final durable fence; work past that fence becomes `unknown` and future attempts are fenced. Preserve enough attempt identity to accept a late authenticated outcome as reconciliation only.
5. Never hold a database transaction open across the network call. The local claim/authorization commit and remote request are separate failure domains.
6. Keep outcome recording idempotent. A late result for the same attempt may resolve `unknown`; a result for a superseded or different attempt must be rejected and audited.
7. Ensure every state transition and audit event commits atomically. Rejected claims must leave no claim token, attempt row, or dispatch event.

A worker-side check immediately before the HTTP call is useful defense in depth, but it cannot close the check/send race. The durable guarantee is that revocation blocks later claim authorizations and that ambiguous in-flight work remains non-retriable until reconciled.

## Finite-state prototype

`benchmarks/probe_outbox_capability_revocation.py` models five traces: revoke-before-claim; claim-then-revoke-before-send-fence; send-fence-then-revoke; late success; and late definitive failure. It asserts:

- revoke-first cannot create a claim;
- a claim revoked before the worker's final send fence is cancelled without sending;
- once the worker passes the send fence, revocation preserves the attempt as `unknown`;
- an in-flight attempt cannot be claimed again;
- a late success or definitive failure can reconcile only that original attempt;
- a wrong-attempt result is rejected without changing `unknown`;
- neither outcome restores capability authorization or permits retry.

The probe is deliberately abstract. It does not use SQLite, processes, the repository's Outbox store, provider HTTP, real credentials, or a concurrent scheduler. It validates the written transition model only. Passing it is not implementation acceptance.

## Required real-store acceptance matrix

| Case | Required assertion |
| --- | --- |
| Evidence expires before claim | Claim rejected; no attempt/token/event |
| Approval references prior evidence revision | Claim rejected even if old revision was once approved |
| Runtime account or region differs | Claim rejected; no cross-account/region fallback |
| Revocation wins claim race | No claim or dispatch event is committed |
| Revocation after claim but before final send fence | Worker cancels; no HTTP request and no dispatch event |
| Send fence wins before revocation | Exactly one attempt exists; state becomes `unknown`; later attempts are fenced |
| Revoke during ambiguous request | Operation is `unknown`; no automatic retry |
| Late success after revoke | Same attempt reconciles to delivered; no new send |
| Late definitive rejection after revoke | Same attempt reconciles to failed; no new send |
| Late result with wrong attempt/scope | Rejected and audited; durable operation unchanged |
| Repeated revocation | Idempotent; revocation sequence never decreases |
| Evidence refresh after revocation | New evidence alone does not re-enable; new explicit approval is required |
| Clock/retry deadline expires during in-flight attempt | Late result may reconcile; no further dispatch |

Every case must assert the complete evidence, approval, revocation, operation, attempt, and append-only event snapshots. Race tests must retain every contender outcome and run against the real store with independent database connections/processes. A synthetic model is not a substitute.

## Decision and non-goals

Adopt the monotonic revocation + immutable evidence/approval revision contract before implementing a production adapter registry. Keep the manifest and this probe research-only until real-store transactions, provider sandbox semantics, operational ownership, and independent security review exist.

This batch does not change production source, schema, credentials, worker, scheduler, provider adapters, runtime, workflow, deployment, release, or `main`. No provider calls or external delivery were performed.
