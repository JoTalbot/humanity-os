# Outbox receiver-commit / sender-outcome crash recovery

Status: research-only two-database protocol probe. No production store, provider, network, or live delivery is used.

## Failure window

A receiver may durably commit an idempotent side effect while the sender crashes before recording the response. The sender's lease/attempt may later expire, but that does not make the operation safe to replay. The operation must remain `unknown` until the sender can reconcile the original stable idempotency key with authenticated receiver evidence.

## Model

`benchmarks/probe_outbox_receiver_crash_recovery.py` uses separate disposable SQLite databases for sender operations/events and receiver idempotency receipts. It models:

1. Sender persists an operation with a stable idempotency key and canonical payload digest.
2. Sender claims the operation.
3. Receiver atomically stores the idempotency key, payload digest, and receipt.
4. Simulated sender crash occurs before local outcome persistence; sender recovery marks the operation `unknown`.
5. Reconciliation looks up the exact key, verifies the payload digest, and records the original receipt as delivered without another receiver side effect.
6. Repeated reconciliation is a no-op. Reusing the key with another payload is rejected.
7. Missing receiver evidence or unavailable lookup leaves the operation `unknown`; neither condition returns it to `pending`.

The sender event table and receiver receipt table both reject UPDATE and DELETE. This models immutable receiver evidence: a later reconciliation must not be able to trust a receipt whose key, digest, or receipt value can be rewritten or removed. Focused regressions attempt both mutations and verify the original receipt plus `PRAGMA integrity_check`. The probe asserts full durable operation/event snapshots and SQLite integrity.

## What this establishes

It demonstrates a narrow protocol shape: receiver idempotency plus a lookup API can close the receiver-commit/local-outcome crash window without blind replay, provided the lookup is authenticated, strongly scoped, and returns a stable digest-bound receipt.

## What it does not establish

The probe does not test real network partitions, provider-specific idempotency retention, authentication, consistency/replication lag, receiver lookup authorization, production DB transactions, capability revocation, lease fencing, or end-to-end delivery. A provider that cannot reliably look up the original idempotency key cannot use this recovery path; the operation remains unknown for operator reconciliation. A timeout or missing response is never definitive not-sent evidence.

## Production acceptance required

Against each real receiver/provider sandbox, separately and explicitly authorized:

- commit at receiver, crash sender before local outcome commit, then lookup the exact idempotency key;
- verify the returned receipt and canonical payload digest match the original immutable operation;
- repeat lookup and verify idempotent reconciliation;
- simulate lookup unavailable, stale/lagging lookup, wrong account/workspace, wrong key, and digest mismatch; all must fail closed;
- prove receiver idempotency retention exceeds the maximum recovery/reconciliation horizon;
- assert no automatic re-send occurs for `unknown`.

No provider calls, production source/schema/API/worker/scheduler/credentials/delivery settings, workflow, deployment, release, or `main` changes are part of this research batch. T2 remains BLOCKED pending real-store acceptance, provider-specific sandbox evidence, independent review, and explicit owner authorization.
