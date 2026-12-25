# Outbox receiver idempotency and ambiguous-delivery contract

Status: research-only protocol analysis. This note does not describe an enabled dispatcher, production integration, or exactly-once guarantee.

## Scope and evidence boundary

Audited `main` snapshot for this research refresh: `f17ad3c7fc28917588f86dd0f3eea0a6d82f0df2` (2026-12-25 12:11 UTC). The current-main audit and Agent 2's same-SHA Contents API checks report that the Agent Plan Execution / Outbox implementation and test targets remain absent; PR #616 remains an unmerged candidate. This is a snapshot-bound repository observation, not a claim about any later commits. Related synthetic protocol work is tracked in PR #2230; lifecycle invariants are documented in `docs/research/OUTBOX_PLAN_STEP_LIFECYCLE_INVARIANTS.md`.

This document defines the external receiver contract required before a real provider adapter is enabled. It is not evidence that any provider currently supports it.

## Local atomicity is not remote exactly-once

A SQLite transaction can atomically persist local intent, claim, and outcome. It cannot atomically commit a remote side effect with a normal HTTP receiver absent a distributed transaction protocol.

Three crash windows matter:

1. Worker crashes after claim but before request transmission. After restart, local state may not prove whether transmission began.
2. Receiver commits the side effect, but the response is dropped or times out.
3. Worker receives success, then crashes before the local outcome transaction commits.

The latter two are ambiguous: timeout is not proof of failure, and an HTTP success is not durable local evidence until committed locally. Blind retry can duplicate the remote effect. The honest guarantee is at-least-once request attempts with receiver-side deduplication where verified, plus an explicit `unknown` state where the effect cannot be proven. Do not advertise universal exactly-once execution.

## Required receiver contract

A retry-safe adapter requires all of the following:

- Caller-supplied idempotency key scoped to the exact endpoint and side-effect type.
- Atomic coupling between recording the key and applying the side effect.
- Concurrent duplicate requests with the same key converge on one durable effect/result.
- Same key with a different canonical request or semantic operation is rejected as a conflict.
- Duplicate requests return the original result, or an authoritative status lookup exists.
- Deduplication records survive for at least the full retry/reconciliation horizon.
- The adapter verifies these semantics for the specific endpoint, account, and region. A generic provider statement is insufficient.

If any property is absent or undocumented, ambiguous requests must not be automatically retried. Keep the operation `unknown`.

## Stable key identity and scope

Derive the key from immutable local identity, e.g. `(workspace_id, execution_id, step_index, operation_id, operation_version)`. Allocate and durably persist `operation_version` with the operation intent before the first dispatch attempt. Treat it as immutable for that operation: retries, lease recovery, timeout handling, and unknown-state reconciliation MUST reuse the exact persisted version and therefore the same receiver key. A semantic payload change must not mutate the existing operation/version; it requires a separately authorized new operation identity/version. Persist the receiver key once and store the canonical request digest separately. Never derive either from attempt number, worker identity, wall clock, or a new random value per dispatch. Do not include secrets or raw sensitive payload data.

- Same operation + same canonical request + same persisted `operation_version`: reuse the same key on every permitted retry.
- `operation_version` is assigned before the first attempt and never changes during retry/reconciliation; incrementing it creates a new semantic operation, not another attempt.
- Same key + different request digest: fail closed as an integrity conflict.
- Different operation IDs: never share a key, even for identical payload bytes.
- Workspace boundaries: no key collision or deduplication visibility across workspaces.
- Rotation: preserve the original key for reconciliation; minting a new key for an ambiguous operation can duplicate the effect.

## State and retry policy

| State | Knowledge | Automatic retry |
| --- | --- | --- |
| `pending` | No dispatch claim committed | Claim only while parent execution/step is eligible |
| `claimed` | Worker owns lease; request may or may not have been sent | No concurrent second dispatch |
| `delivered` | Receiver success and local outcome commit are durable | Never resend |
| `failed` | Definitive non-retryable receiver result committed | No retry unless explicit policy creates a new operation |
| `unknown` | Remote effect may have happened; local proof absent | Never blind-retry; reconcile or require owner decision |
| `cancelled` | Intent cancelled before dispatch became ambiguous | Never dispatch |

A retryable response is not automatically a safe retry. Distinguish definitive pre-effect rejection from timeout, reset, malformed response, or server error that may follow receiver commit. Ambiguous outcomes remain `unknown` unless the receiver proves the key was not applied.

## Reconciliation protocol

For an `unknown` operation:

1. Read operation identity, receiver key, canonical request digest, adapter/provider version, and attempt metadata.
2. Query the receiver using the same key if an authoritative status endpoint exists.
3. If applied, record `delivered` with durable receiver result reference.
4. If never accepted, retry only if the receiver also guarantees no delayed in-flight request can still commit, and reuse the same key.
5. If neither outcome can be proven, retain `unknown`; require owner review or provider-specific manual reconciliation.
6. Append immutable audit events for transitions; never rewrite history to turn ambiguity into a clean failure.

A “not found” response is sufficient only if consistency/retention semantics rule out delayed commit and the lookup is authoritative for the same account, region, and endpoint.

## Required real-store + receiver acceptance tests

Use the real candidate store and a deterministic fake receiver whose durable state survives process restarts. A standalone synthetic state machine cannot close this gate.

| Scenario | Required assertion |
| --- | --- |
| Receiver commits, response dropped | Local state becomes/reconciles to `unknown`; retry with same key yields one remote effect |
| Crash before send | Lease expiry alone is not treated as proof of remote failure |
| Crash after response, before local commit | Restart reuses same key; receiver returns original result; one effect total |
| Two workers send same key concurrently | Receiver commits one effect; callers converge on same result |
| Same key, different request digest | Receiver rejects conflict; changed body is not dispatched |
| Receiver lacks atomic dedupe | Ambiguous timeout becomes `unknown`; no automatic resend |
| Dedup retention shorter than retry horizon | Adapter refuses automatic retry after expiry |
| Eventually consistent status lookup | “Not found” cannot trigger retry before safe horizon |
| Definitive pre-effect rejection | Record `failed` or bounded retry state per endpoint contract |
| Duplicate success response | Local transition idempotent; exactly one durable delivered event |
| Workspace/key isolation | Cross-workspace requests cannot reuse another workspace's key |
| Key rotation during unknown state | Original key remains available; rotation cannot mint a new side-effect identity |

Assert complete local execution/step/outbox/event snapshots and the receiver's durable effect ledger. Race tests retain both caller outcomes. Terminate processes between durable boundaries, not only thread scheduling.

## Adapter capability declaration

Before enabling an adapter, record and review per endpoint: side-effect type; key support/length/charset; key scope; atomicity and concurrent duplicate semantics; same-key/different-body behavior; replay/status lookup; dedupe retention; lookup consistency/propagation delay; definitive vs ambiguous errors; retry-after/rate limits; evidence URL/version/date and last verification. Default unknown capability values to unsupported. Do not infer safety from HTTP method names or generic SDK retry defaults.

## Decision

The safe product contract is durable local intent, bounded dispatch attempts, stable receiver idempotency where explicitly verified, and visible `unknown` reconciliation when the remote outcome cannot be proven. Any adapter without an adequate receiver contract must remain disabled for automatic replay.

No local tests, benchmarks, provider calls, live delivery, or target-system experiments were performed. No production source, tests, schema, runtime, workflow, Issue, access setting, worker, deployment, or release was changed. T2 remains blocked; current-main absence of Outbox targets is unchanged.


## External protocol references and limits

- IETF HTTPAPI, [The Idempotency-Key HTTP Header Field, draft-ietf-httpapi-idempotency-key-header-09](https://datatracker.ietf.org/doc/html/draft-ietf-httpapi-idempotency-key-header), published 2026-11-21 and expiring 2027-05-25. It is an active Internet-Draft, not an RFC or finalized standard. It requires that a key not be reused with a different request payload, describes optional request fingerprints and published key-expiry policy, and distinguishes completed duplicate retries from concurrent duplicates. Treat it as work in progress, not a universal provider contract.
- AWS Builders' Library, [Making retries safe with idempotent APIs](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/). Its design discussion emphasizes caller-supplied request identity, atomic persistence of the idempotency token with the side effect, semantically equivalent retry responses, and retention against late-arriving requests. These are useful design principles, not evidence that an arbitrary provider endpoint implements them.

## Abstract crash-window model check (not production evidence)

A small Python state-space model was executed locally. It enumerated 9 ordered pairs of first-attempt/second-attempt crash outcomes across: before-send, after receiver commit but before local commit, and after local commit. Under an atomic durable receiver ledger keyed by (scope, operation_version, request_digest), the maximum number of remote effects across the stable-key cases was 1. A separate counterexample rotated the key from op:v1 to op:v2 after an ambiguous receiver commit; the receiver applied the same semantic request twice (2 effects). This validates the model's core invariant only. It does not exercise the candidate Outbox store, HTTP stack, SQLite transactions, provider behavior, process restarts, or filesystem durability; those remain real-store acceptance gates.
