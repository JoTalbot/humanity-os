# Outbox external freshness root — wire contract and dispatch boundary

Decision: close — исследовательская запись завершена; выводы остаются non-production, а реализация требует отдельного принятого implementation issue и независимой проверки гарантий.

Status: research specification; no provider or production adapter selected.

This document turns the promotion protocol into a minimum client/root contract. It deliberately separates freshness authorization from delivery semantics: a root receipt can prove that an attempt was authorized, but cannot prove that a remote provider applied the effect exactly once.

## 1. Canonical operation scope

Every root key must identify the complete side-effect namespace, not merely a local operation UUID:

`scope = (tenant/account, provider, region, endpoint identity, resource namespace, operation_id)`

The canonical scope encoding is versioned and domain-separated. A scope collision across tenants, provider regions, or side-effect namespaces is a security failure. Human-readable endpoint aliases are metadata only; they are not authority identities.

All request digests use a specified canonical byte representation (for example, a pinned RFC 8785 profile) and a domain tag. The canonicalization version is part of the digest input. Reject duplicate JSON keys, non-finite numbers, invalid Unicode, and values outside the documented JSON data model before digesting. Do not rely on language-specific dictionary serialization.

## 2. Operation advance request

A root advance request contains:

- protocol and canonicalization versions;
- pinned `root_id`;
- `authority_id` and `authority_epoch`;
- canonical operation scope;
- exact expected tuple: `(generation, attempt_count, chain_head)`;
- exact successor tuple;
- stable `request_id`;
- digest of the immutable request/result identity;
- client workload identity and authorization context.

The root performs one linearizable transaction:

1. Look up `request_id` in the durable request-result ledger.
2. If found with the same canonical digest, return the original immutable result.
3. If found with a different digest, return typed equivocation; do not mutate state.
4. Otherwise compare the active authority incarnation and epoch, then compare the complete expected operation tuple.
5. Validate the permitted successor relation and caller authorization.
6. Atomically write the successor high-water tuple and immutable request-result record.
7. Return a receipt for that committed transition.

A stale tuple, inactive authority, authorization failure, and unknown outcome are distinct results. A timeout is always UNKNOWN until the same request ID is resolved. A client must never generate a replacement ID merely because the response was lost.

## 3. Receipt contract

A receipt must bind at least:

`(protocol_version, root_id, root_epoch, authority_id, authority_epoch,
scope_digest, request_id, request_digest, previous_tuple, next_tuple,
root_commit_sequence, result_code, signing_key_id)`

The root authenticates the receipt with a key whose trust anchor is pinned outside the candidate journal/anchor restore domain. Clients verify the signature, root identity, protocol version, scope, request digest, expected and successor tuples, and authority incarnation before accepting it. A valid signature over the wrong scope or request is not authorization.

Receipts are immutable. Replaying the same request ID and digest returns the same logical receipt and commit sequence; it must not mint a new transition. Receipt verification does not depend on wall-clock freshness alone. If key rotation is supported, the root must publish an authenticated key-transition chain and retain old verification keys for the complete receipt/recovery horizon.

## 4. Dispatch and receiver boundary

The safe coordinator order is:

1. Freeze the canonical payload and compute its stable digest.
2. Durably bind the request ID and payload digest in the local journal.
3. Obtain/resolve the root advance using the same stable request ID.
4. Verify the signed receipt against the exact operation scope and payload/attempt identity.
5. Persist the receipt locally before dispatch.
6. Call the receiver with the frozen payload and receipt/idempotency identity.
7. Persist the receiver result; resolve ambiguous receiver outcomes using the same provider idempotency key or authoritative result lookup.

The receiver adapter must reject a missing, malformed, wrong-scope, wrong-authority, or digest-mismatched receipt. It must deduplicate by a stable effect identity derived from the operation scope and attempt/request identity. A local coordinator check alone is insufficient if other workers can call the receiver directly.

There is an unavoidable distinction between authorization and effect delivery:

- The root CAS can ensure only one successor attempt is authorized for an expected predecessor.
- It cannot make a non-transactional remote provider participate in the root transaction.
- If a provider supports durable idempotency, use a stable provider key and verify its retention horizon.
- If a provider exposes authoritative request-result lookup, use it to resolve UNKNOWN outcomes.
- If neither exists, an ambiguous provider call remains quarantined; automatic replay is not justified.

A root receipt is not a provider receipt. Never describe root CAS success as proof of delivery.

## 5. Retention and recovery horizon

The root must retain request ID, canonical digest, and immutable result for at least the maximum of:

- client retry horizon;
- queue/redrive retention;
- journal and backup restore horizon;
- provider idempotency/result-lookup horizon;
- incident investigation and disaster-recovery horizon.

If any of these horizons is unbounded or cannot be established, either retain a compact tombstone indefinitely or explicitly narrow the guarantee. Deleting the result and later accepting the same ID as new creates an ABA/equivocation window.

Root backups must preserve the request-result ledger and high-water tuples atomically. A restored root snapshot is not fresh merely because its internal hash chain verifies; it requires an independent higher-order recovery authority or anti-rollback guarantee suspension.

## 6. Required failure-injection matrix

| Injection point | Required post-restart behavior |
| --- | --- |
| Before local request binding | No root transition and no receiver call |
| After local binding, before root request | Same payload resumes; changed payload is rejected |
| Root commits, response is dropped | Same request ID resolves the original receipt |
| Root rejects stale expected tuple | No receiver call; reconcile from root |
| Receipt response is altered or signed by an unpinned key | Reject before dispatch |
| Receipt is valid but for another scope/request/payload | Reject before dispatch |
| Root commits, local receipt persistence fails | Resolve same request ID; do not allocate another |
| Local receipt persists, process crashes before receiver call | Resume using the same receipt and effect identity |
| Receiver commits, response is dropped | Resolve by provider idempotency/result lookup; otherwise quarantine |
| Old authority or stale worker resumes | Root/receiver fencing rejects stale authority; no new effect |
| Root is unavailable or its identity is uncertain | No local fallback and no receiver call |
| Root restore loses a request result | Do not treat the ID as new; quarantine or invoke independent root recovery |

## 7. Acceptance gates before provider selection

- Canonicalization test vectors are shared across every client language.
- Root CAS is linearizable under concurrent same-predecessor requests.
- Same-ID/same-digest retries return the same immutable result across restart and backup restore.
- Same-ID/different-digest requests fail closed before any state mutation.
- Signed receipt verification rejects wrong root, scope, authority, epoch, payload, tuple, key ID, and protocol version.
- Receiver adapter independently validates receipt and deduplicates the effect identity.
- Fault injection covers every row in the matrix, including lost responses after durable commit.
- IAM, key custody, backup restore, endpoint control, and break-glass paths are verified in the actual provider account/project.
- Provider idempotency/result lookup and retention semantics are demonstrated in a sandbox before enabling retries.

## 8. Non-claims

This contract is not an implementation and does not select a provider. It does not establish that a root service is linearizable, independently administered, independently recoverable, or resistant to coordinated rollback. It does not create a distributed transaction with a provider. Without provider idempotency or authoritative result lookup, exactly-once external effects remain unproven and ambiguous outcomes must remain quarantined.
