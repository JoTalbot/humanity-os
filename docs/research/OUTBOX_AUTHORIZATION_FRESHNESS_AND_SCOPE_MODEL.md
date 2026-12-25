# Research: Outbox authorization freshness and scope model

## Purpose

R91 defines immutable evidence and approval revisions, monotonic revocation, and the in-flight outcome boundary. This follow-up turns the claim-time predicates into an executable, dependency-free state model. It is research only: it does not change production authorization, schema, storage, workers, adapters, or delivery.

## Claim-time invariant

A new claim is accepted only when all of the following are true at one logical decision point:

- The capability is active and the operation is pending.
- Evidence and approval are both within half-open validity intervals: `valid_from <= now < valid_until`.
- The approval references the exact current evidence digest.
- Approval scope equals evidence scope and the runtime-resolved scope exactly.
- Approval's captured revocation sequence equals the current monotonic revocation fence.

Scope is the complete tuple: provider, API version, exact endpoint, account/merchant, region, and side-effect type. A mismatch in any field rejects the claim. No fallback or partial match is modeled.

## Refresh and re-approval

Evidence refresh installs a new immutable revision but does not reactivate capability. A new approval must reference the new evidence digest, exact scope, validity interval, and current revocation sequence. Repeated revocation is idempotent in this model; the sequence advances once for the active-to-revoked transition. Re-approval does not decrement or erase the sequence.

## In-flight boundary

Revocation after claim changes the operation to `unknown`. A late outcome may reconcile only the original attempt and exact scope captured at claim time. It cannot authorize a second claim. The model deliberately does not claim that a local check can retract an already-sent remote request.

## Executable probe and regressions

- `benchmarks/probe_outbox_authorization_matrix.py` exercises exact-scope acceptance, per-field mismatch rejection, validity boundaries, repeated revocation, and evidence-refresh/re-approval.
- `tests/test_outbox_authorization_matrix_probe.py` adds focused regressions for stale evidence digest, stale revocation sequence, wrong attempt, and wrong-scope late outcomes.

## Limitations

This is an in-memory sequential model. It does not test SQLite transaction isolation, independent connections/processes, crash recovery, durable event atomicity, provider semantics, or production Outbox acceptance. It must not be used as evidence that T2 is implemented or unblocked. Real-store acceptance remains a separate requirement.
