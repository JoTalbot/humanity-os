# Outbox claim-event identity and equivocation boundary

Status: synthetic research model only. No production store, worker, provider, credential, or network is used.

## Research question

R257 makes redelivery of an already accepted claim idempotent by attempt ID. That is necessary for at-least-once event delivery, but attempt-ID equality alone does not prove that a redelivered event is the same immutable claim. A broker message can be duplicated exactly, or an event ID / attempt ID can be reused with altered operation, workspace, payload, authorization revision, or claim-token binding.

The acceptance boundary must distinguish:

- **Exact redelivery:** same event ID and same canonical immutable envelope. Acknowledge as an idempotent no-op, even if the original attempt has since become `unknown` or terminal.
- **Event equivocation:** same event ID but any immutable field differs. Reject and audit; never replace the accepted fingerprint or mutate the attempt.
- **Attempt rebinding:** a different event ID tries to create an already-bound attempt ID. Reject; do not reinterpret it as a duplicate of the original event.
- **Rejected first delivery:** no accepted attempt/fingerprint is written. Repeated delivery remains rejected while the same authorization/capability predicate remains false.

## Immutable claim envelope

The probe binds the following fields into deterministic UTF-8 JSON (sorted keys, compact separators) and SHA-256:

`event_id`, `attempt_id`, `operation_id`, `operation_version`, `workspace_id`, `payload_sha256`, `authorization_revision`, and `claim_token_digest`.

The model validates exact runtime scalar types before hashing or map lookup: all identifiers/revisions/digests must be non-empty strings, the version must be an exact positive JavaScript safe integer in `[1, 2^53 - 1]` (booleans and floats rejected), and digests must be lowercase 64-character SHA-256 hex. Malformed objects fail closed without mutating ledger state. The upper version bound prevents Python integers that JavaScript `Number` cannot represent exactly from producing ambiguous cross-runtime fingerprints. String fields must also be valid UTF-8 scalar text: unpaired Unicode surrogates are rejected before canonical serialization, because JSON escaping can otherwise defer a `UnicodeEncodeError` until fingerprint calculation. It stores the accepted fingerprint before any duplicate can be classified as idempotent. The claim token itself is not stored in this synthetic envelope, only its digest.

## State-machine rules

1. First delivery is accepted only if the envelope is well formed and capability plus authorization evidence are currently valid.
2. An accepted `event_id` is permanently bound to its first fingerprint. Same fingerprint is idempotent; a different fingerprint is equivocation.
3. An `attempt_id` is permanently bound to one accepted `event_id`. A second event ID cannot claim that attempt.
4. Exact redelivery does not create a new attempt, re-evaluate authorization, or move the attempt state. This preserves R257 semantics after revocation or evidence expiry.
5. Revocation changes in-flight `claimed` attempts to `unknown`; it does not erase accepted event identity or prove that the remote effect did not occur.
6. Conflicting outcomes and stale attempt results remain outside this probe; they require the existing outcome/reconciliation contract.

## Regression and probe coverage

`tests/test_outbox_claim_event_equivocation.py` covers exact redelivery after revocation, seven immutable-field mutations under a reused event ID, distinct event IDs for one attempt, canonical serialization stability, malformed digests, boolean-as-integer rejection, wrong runtime scalar types (including unhashable IDs and non-string digests), non-envelope inputs, repeated rejected claims, and operation-version boundaries at `1`, `2^53 - 1`, `0`, `-1`, `2^53`, boolean, float, string, and null.

Run:

```bash
python benchmarks/probe_outbox_claim_event_equivocation.py --summary
pytest -q tests/test_outbox_claim_event_equivocation.py
```

Expected bounded result: 9 scenarios, 7 event-equivocation rejections, 1 exact-redelivery idempotent no-op, and 1 distinct-event/attempt-rebinding rejection.

## Production implications and limits

A production implementation should persist an immutable canonical envelope or its authenticated digest in the same transaction that creates the attempt and append-only claim event. On redelivery, it must load the stored fingerprint by event ID and compare exact bytes/digest; it must not trust a caller-provided `same_event=true` flag or recompute identity from mutable current operation state. A uniqueness constraint should bind both event ID and attempt ID, with a durable audit outcome for conflicting reuse.

This model is single-process and deterministic. It does not prove transaction isolation, unique-index behavior under concurrent writers, signature authenticity, broker delivery guarantees, token secrecy, or provider idempotency. Those require production-store fault injection and broker/provider-specific evidence. No production Outbox/store/schema/API/worker/provider/delivery/workflow/runtime/credentials/deployment/release changes are made. T2 production Outbox acceptance remains BLOCKED.
