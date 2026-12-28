# Outbox receipt equivocation and replay research

Status: synthetic SQLite/HMAC model only. No provider, production database, credential,
or delivery endpoint is contacted. This work does not implement or approve T2 dispatch.

## Question

A trusted adapter can authenticate one receipt and bind it to one persisted operation.
But what if the same operation has multiple independently authenticated receipt records?
Can one lookup report delivery while another signed receipt reports rejection, a different
payload digest, or a different provider scope?

A single-receipt verifier does not answer this. The sender must not silently choose the
receipt that happens to produce the desired terminal state.

## Model and policy

The disposable model stores an immutable operation identity and an append-only receipt
log. The adapter accepts only operation and receipt identifiers. For reconciliation it:

1. Loads the persisted operation, including its idempotency key, scope, and exact envelope.
2. Authenticates the requested receipt and verifies its row ID, canonical body, and schema.
3. Scans the receipt log for all independently authenticated records bound to that operation.
4. Requires every such record to match the persisted key, scope, and envelope digest.
5. Treats multiple copies with the same terminal outcome as consistent evidence.
6. Returns receipt_equivocation if authenticated records disagree on outcome or identity.
7. Never enables replay, including after rejection or equivocation.

Unauthenticated rows are ignored as evidence. Authenticated but malformed canonical bodies (including escaped lone Unicode surrogates) are treated as equivocation only after their embedded receipt ID matches the persisted receipt-row ID. A signed body replayed under a different row ID is ignored as unbound evidence, even when its JSON cannot be canonicalized; a correctly row-bound malformed body fails closed for its bound operation. They cannot override a valid signed record,
although a real store still needs resource limits and abuse controls to prevent storage
exhaustion. A signed but unknown outcome, wrong scope, or wrong envelope digest is treated
as equivocation and requires manual reconciliation.

## Focused scenarios

- One valid accepted receipt reconciles the original operation.
- Multiple distinct receipt IDs carrying the same accepted outcome are idempotent evidence.
- Accepted and rejected signed receipts for one operation fail closed, regardless of which
  receipt ID the caller requested.
- Signed records with mismatched scope or envelope digest are treated as equivocation.
- Unauthenticated noise cannot override authenticated evidence.
- Replaying a signed body under a different receipt-row ID fails row-ID binding.
- Missing operation or receipt remains unverified.
- Append-only triggers reject ordinary row mutation/deletion.

## Interpretation

The model explores a conservative rule for providers whose receipts are immutable terminal
statements. If a provider documents evolving receipt states, the adapter must instead model
a signed monotonic version/sequence contract and reject stale or forked versions. It must
not infer that the last row inserted is authoritative: insertion order is not provider
causality. A production contract needs provider-specific receipt IDs, sequence/version
semantics, signature coverage, event retention, key rotation, and exact account/region/
endpoint scope.

Scanning all receipts is deliberately simple and is not a production query plan. A real
store needs an indexed operation-to-receipt relation, bounded result counts, transactional
snapshot semantics, and explicit behavior when the evidence set is incomplete or paginated.
If the adapter cannot establish a complete evidence set, it must return unknown/manual
review rather than selecting one receipt.

HMAC is a test fixture, not a production provider cryptographic design. SQLite triggers do
not protect against schema owners, file replacement, privileged rollback, or compromised
processes. The probe does not establish provider behavior, real-store durability, or
exactly-once delivery.

## Production acceptance gates

- Define whether receipts are immutable terminal statements or versioned state updates.
- Require unique provider receipt/event IDs and a signed operation identity, key, scope,
  envelope digest, outcome, and version/sequence where applicable.
- Read the complete relevant receipt set from a consistent store snapshot; prove pagination
  completeness and bound the scan.
- Detect conflicting signed terminal outcomes and stale/forked versions.
- Test replay, duplicate, delayed, reordered, cross-scope, and conflicting receipts against
  a provider sandbox and fault-injected real store.
- Obtain independent security review and explicit owner authorization for the exact
  provider/account/region/side-effect scope.

T2 production Outbox acceptance remains **BLOCKED**. No production Outbox/store/schema/API/
worker/provider/delivery/workflow/runtime behavior is changed.
