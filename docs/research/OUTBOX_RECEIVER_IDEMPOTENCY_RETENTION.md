# Receiver idempotency retention and safe reconciliation horizon

Status: synthetic research model. No provider is contacted and no production code is changed.

## Research question

A scoped idempotency key prevents duplicate effects only for as long as the receiver promises to remember it. What happens when a sender recovers an `unknown` operation after that retention window?

The previous R214 model establishes the receiver namespace as `(provider, provider_account, tenant, idempotency_key)` and binds a canonical envelope digest to the operation. That is necessary, but not sufficient: the same scoped key can become reusable after a provider expires its receipt. A lookup miss after expiry is not evidence that the original side effect never happened.

## Model and findings

The standalone probe models two possible receiver policies:

- **Retain tombstone:** the receiver expires the full receipt but retains enough key history to reject reuse. This can prevent a second effect, but does not by itself provide a retrievable receipt for reconciliation.
- **Forget after TTL:** the receiver deletes the old key record and accepts the same key again. A retry can create a second logical effect even when the payload is byte-for-byte identical.

The sender model therefore treats the provider's guaranteed retention horizon as a hard reconciliation boundary. Before that boundary, it may reconcile only an exact scoped receipt whose digest matches the stored intent. At or after the boundary, it fails closed and leaves the operation `unknown`. It never turns a lookup miss into `pending` and never replays automatically.

The guarantee must be conservative: use the provider's documented minimum retention, subtract clock uncertainty and operational margin, and anchor the deadline to the earliest possible first acceptance/send time. If the first-send time is uncertain, retention evidence is missing, or the provider can evict records earlier under load, the sender must not assume the full nominal TTL remains.

## Production acceptance questions

For every provider, account type, region and endpoint:

1. What is the documented minimum idempotency retention, and does it reset on duplicate requests?
2. Is the receipt retrievable for the full retention interval, or is only duplicate suppression guaranteed?
3. Can keys be evicted early, partitioned, or scoped differently by endpoint/account?
4. Does a same-key request after expiry execute again, return an old result, or fail?
5. Is there a separate durable operation lookup API whose retention exceeds the idempotency-key TTL?
6. What clock-skew bound and safety margin are justified, and how is the first-send timestamp persisted?
7. Can provider account migration, region failover, or endpoint changes alter the key namespace?
8. What evidence distinguishes definitive not-sent from possibly-sent after a process crash?

Required sandbox cases include exact duplicate inside TTL, same key with changed digest inside TTL, lookup at TTL minus one, exact expiry boundary, lookup after expiry, key reuse after expiry, early eviction, provider lookup outage, account/region change, and clock uncertainty. Capture the provider's returned request/receipt IDs and verify the actual side-effect count at the receiver.

## Required sender rule

A provider's idempotency TTL is not a retry budget. It is at most a bounded interval during which duplicate suppression and receipt lookup may be available. Once the conservative horizon expires, an ambiguous operation remains `unknown` pending an independently authenticated reconciliation path or explicit human resolution. Do not retry with a new key: that creates a new logical operation and can duplicate the effect. Do not retry with the old key unless the provider contract proves the key remains reserved and its semantics remain stable.

## Limits

The probe is a small deterministic state model, not a provider emulator, distributed-clock proof, or production Outbox test. Its two receiver policies are illustrative. It does not establish any provider's real TTL, early-eviction behavior, lookup consistency, authentication, or exactly-once semantics. T2 remains BLOCKED until production real-store acceptance, provider-specific sandbox evidence, independent review, and explicit owner authorization.
