# Outbox witness protocol — monotonic epoch and authority promotion

Decision: close — исследовательская запись завершена; выводы остаются non-production, а реализация требует отдельного принятого implementation issue и независимой проверки гарантий.

Status: research-only protocol proposal. No provider, cloud account, cryptographic key hierarchy, or production integration is selected.

## Why a second durable store is not automatically a witness

The external-anchor restore threat model found that a transactional primary can be restored and promoted behind the same endpoint. A second database with the same administrators, backup operators, credentials, or restore workflow is not an independent witness. The protocol must make the witness's authority identity and promotion history survive every recovery path that can replace the primary.

This note specifies a minimal provider-neutral protocol to prototype before selecting DynamoDB, Spanner, or another service.

## Safety properties

For one logical Outbox operation, define the journal tuple:

`J = (operation_id, scope_fingerprint, idempotency_key_fingerprint, authority_epoch, generation, attempt_count, chain_head)`

The witness stores the highest accepted tuple and a stable request-result ledger. The following invariants are mandatory:

1. **Monotonicity:** the witness never accepts a lower authority epoch, generation, attempt count, or a different chain head at an already committed generation.
2. **Single successor:** from one expected tuple, at most one distinct successor can commit.
3. **Idempotent uncertainty resolution:** retrying a committed witness request ID with identical bytes returns its original result; reuse with different bytes is rejected.
4. **No unanchored dispatch:** the receiver is never called until the exact attempt tuple is durably committed at the witness and verified against the local authenticated journal.
5. **No silent reset:** missing witness state, unknown authority incarnation, stale read, restore ambiguity, or unavailable witness quarantines the operation. A fresh empty record is not a recovery strategy.
6. **Promotion is explicit:** replacing the primary authority requires a separately authorized, strictly increasing epoch transition at the witness. Repointing an endpoint is not promotion.
7. **No exactly-once claim:** the protocol establishes monotonic evidence and stable idempotency identity only. Delivery semantics still depend on the real provider's idempotency, retention, and reconciliation contract.

## Trust and failure domains

The design has three roles:

- **Primary journal:** stores full signed attempt records and request bindings. It may be restored from backup.
- **Monotonic witness:** stores a compact high-water tuple, authority incarnation, stable request IDs/results, and promotion epoch. It must have a separate administrative identity and backup/restore boundary from the primary.
- **Promotion root:** authorizes authority replacement. Its signing key or monotonic counter must not be recoverable by the same principals or from the same backup domain as either database. If this independence cannot be demonstrated, the system cannot claim protection against coordinated rollback of all three.

Application credentials may advance an operation's witness tuple but must not restore, delete, recreate, change IAM, or promote the witness. Recovery credentials must not be available to the dispatcher. Promotion requires two-person approval and an append-only audit trail outside both database restore domains.

A witness that is merely a second table in the same cloud account is not automatically independent. The deployment review must enumerate account/project, organization policy, IAM principals, break-glass roles, backup vault, encryption-key administrators, region, DNS/endpoint routing, and audit-log retention.

## Normal advance protocol

For attempt index `n`, use a stable request ID derived from immutable operation identity and attempt index (for example, a canonical structured encoding, not delimiter concatenation).

1. Read and verify the authoritative witness tuple using a strongly consistent read.
2. Verify the local journal's complete authenticated chain. Reject if its operation identity differs, its generation is ahead of the witness, or it cannot reconstruct the witness's current chain head.
3. Bind the canonical request digest and append the immutable local attempt record using a local compare-and-swap on the expected attempt count.
4. Submit `Advance(expected_tuple, next_tuple, request_id, payload_digest)` to the witness. The witness atomically:
   - checks the exact expected authority epoch, generation, count, and head;
   - checks the request ID has not been used with a different payload;
   - commits the next tuple and the stable request result.
5. On timeout, resolve the *same* request ID through the authoritative witness read path. Do not allocate a new request ID or attempt.
6. Verify the returned tuple exactly equals the local journal's signed next tuple. Any mismatch quarantines.
7. Only after this verification may the receiver be called with the operation's stable provider idempotency key.
8. On process restart, repeat from step 1. A witness tuple ahead of the journal means local recovery is incomplete: recover the exact journal record from a trusted backup or quarantine. Never synthesize a missing attempt from the witness head alone.

This ordering intentionally prefers false quarantine over replay. A witness commit followed by local journal loss can reduce availability, but must not authorize a second effect.

## Witness record shape

Minimum logical record (encoding and storage schema remain provider-specific):

| Field | Purpose |
| --- | --- |
| operation ID | Stable primary key for the logical side effect |
| scope fingerprint | Bind tenant/provider/endpoint/side-effect scope |
| idempotency-key fingerprint | Bind the provider's stable deduplication identity |
| authority incarnation | Distinguish the current primary from a restored/replaced copy |
| authority epoch | Monotonic promotion counter |
| generation / attempt count | Reject stale and competing successors |
| chain head | Bind the exact authenticated local attempt history |
| last request ID + payload digest | Resolve lost CAS responses without allocating another attempt |
| last committed result | Return the original transition result on idempotent retry |
| schema/protocol version | Reject incompatible or ambiguous recovery state |

Wall-clock timestamps are audit metadata only. They do not establish monotonic ordering.

## Authority promotion protocol

Promotion is a separate administrative state machine, not a normal application write.

1. Freeze dispatch for the affected operation scope and revoke the old primary's write credentials.
2. Identify the candidate restored primary and verify its backup provenance. Treat its contents as untrusted until reconciled against the witness high-water tuples.
3. Obtain an authorization record from the promotion root containing the old incarnation, new unique incarnation, strictly greater epoch, candidate identity, scope, reason, approvers, and a stable promotion request ID.
4. Commit the promotion record to the witness using compare-and-swap against the exact prior epoch/incarnation. The witness must reject a repeated request ID with different contents and any non-increasing epoch.
5. Verify the committed promotion through a strongly consistent read. Update the primary endpoint only after the witness commit is verified.
6. Reconcile every in-flight operation. A candidate primary behind the witness cannot dispatch until the missing authenticated history is restored and verified. If history cannot be recovered, keep the operation quarantined and reconcile with the real provider.
7. Record the endpoint/routing change and evidence in the independent audit system. Re-enable dispatch only after a separate release gate.

If the witness itself is restored or replaced, the promotion root must prove a higher epoch than any prior witness incarnation. If that cannot be proved, all affected operations remain quarantined. Never initialize a replacement witness at epoch zero.

## Required failure-injection matrix

| Scenario | Injection | Required outcome |
| --- | --- | --- |
| Competing advances | Two writers use same expected tuple, different request IDs | Exactly one commits; loser reloads and does not dispatch |
| Identical retry | Drop response after witness commit | Same request ID returns byte-identical committed result |
| Request equivocation | Reuse request ID with different payload digest | Reject; no tuple mutation |
| Local journal rollback | Restore journal behind witness | Quarantine before receiver call |
| Primary rollback | Restore primary and point endpoint to it | Incarnation/epoch mismatch; no dispatch |
| Coordinated primary + journal rollback | Restore both to a mutually consistent old image | Witness high-water mismatch; no dispatch |
| Witness restore | Restore witness behind promotion root | Reject witness identity/epoch; no automatic reset |
| Witness unavailable | Timeout, stale read, or unknown consistency | Quarantine; no local-only fallback |
| Lost promotion response | Promotion commits but response is dropped | Resolve same promotion request ID; do not repeat with a new epoch |
| Stale endpoint | DNS/config points to retired primary | Incarnation pin fails; no dispatch |
| Credential separation | Dispatcher attempts restore/delete/IAM/promotion | Denied and independently audited |
| Backup restore drill | Restore into isolated environment | Verify IAM, keys, audit, retention, endpoint pins, and epoch before promotion |
| Provider retention expiry | Retry occurs after provider deduplication retention | No new attempt; require provider reconciliation or quarantine |

The fake witness must model atomic CAS and idempotent request resolution. Tests should inject failures immediately before and after each durable boundary, including response loss after commit. Tests against a fake establish state-machine behavior only; cloud acceptance requires fault injection against the exact configured accounts, IAM roles, backup vaults, restore workflow, and routing.

## What this protocol does not solve

- Compromise or rollback of the promotion root itself.
- A malicious or faulty witness that violates its documented consistency contract.
- Provider behavior that lacks stable idempotency or authoritative reconciliation.
- Machine power-loss durability beyond the selected storage service's documented guarantees.
- Exactly-once delivery across independent systems.
- Automatic recovery when the only surviving copy of an authenticated attempt record is missing.

These are explicit deployment and threat-model limits, not assumptions to hide behind a generic "durable database" label.

## Research decision

Prototype the witness as a separate fake with a single atomic state transition and durable request-result ledger. Add deterministic race, response-loss, rollback, and promotion tests. Keep the existing coordinator research-only until those tests pass and a real deployment can demonstrate separate administrative/backup failure domains. Do not select a cloud provider or introduce an SDK in this step.
