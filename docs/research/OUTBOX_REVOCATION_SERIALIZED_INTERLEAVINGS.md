# Exhaustive serialized interleavings for Outbox revocation and late outcomes

Status: synthetic finite-state research only. No production store, provider, credential, or delivery endpoint is contacted.

## Question

The existing revocation contract describes the important pairwise orders (claim before/after revoke) and permits a late authenticated result to reconcile the original attempt. This probe checks whether those rules remain coherent when revocation, evidence expiry, duplicate outcomes, conflicting outcomes, and wrong-attempt results are interleaved in every serialized order.

## Model

Eight events are enumerated in all 8! = 40,320 permutations:

- initial claim;
- a later retry-claim attempt;
- capability revocation;
- evidence expiry;
- late success for the original attempt;
- late definitive failure for the original attempt;
- duplicate success for the original attempt;
- success carrying a wrong attempt identity.

The model separates three independent dimensions:

- **Capability state** controls whether a new claim is authorized.
- **Evidence validity** controls whether the authorization evidence may be used for a new claim.
- **Attempt state** records whether an already-authorized operation is pending, claimed, unknown, or terminal.

A claim requires both an active capability and unexpired evidence. Revocation disables the capability and moves a claimed operation to `unknown`, because the in-flight external outcome may be ambiguous. Evidence expiry only invalidates evidence for future claims; it does not revoke the capability and does not retroactively cancel an already-authorized in-flight attempt. A late authenticated outcome may reconcile the original claimed/unknown attempt. A duplicate of an already accepted identical outcome is idempotent even after terminal reconciliation; a conflicting terminal outcome and a wrong-attempt result are rejected.

This distinction is deliberate: expiry of the proof used to authorize a claim is not equivalent to a new revocation decision. If a product policy requires expiry to cancel in-flight work, that must be modeled as a separate explicit cancellation/fencing event with its own ordering contract, not smuggled into the `expire` transition.

## Safety invariants

Checked after every event in every schedule:

1. At most one attempt is created for the logical operation, including after a second claim event.
2. No terminal outcome is accepted without the original attempt and claim token.
3. At most one distinct terminal outcome is accepted.
4. Unknown is never capability-active.
5. Unknown or terminal reconciliation retains exactly one original attempt.
6. Revocation prevents future claims.
7. Expired evidence prevents future claims without changing capability state.
8. Evidence expiry after claim does not erase the in-flight attempt or prevent its late outcome from reconciling.

The regression suite pins revoke-before-claim, expiry-before-claim, expiry-after-claim, late-success-after-revoke, duplicate idempotence after terminal reconciliation, wrong-attempt rejection, and conflicting-outcome rejection.

## Interpretation

This is exhaustive only over the stated eight-event finite model and its serialization semantics. It does not explore simultaneous database transactions, scheduler fairness, process crashes, storage durability, SQL isolation, network delivery, provider idempotency, or every possible transition. The accepted late result is modeled as already authenticated and correctly scoped; authentication and scope verification remain external prerequisites.

A passing result demonstrates internal consistency of this abstract transition contract, not production Outbox acceptance. Real-store acceptance must still use independent connections/processes, fault injection, complete operation/attempt/event snapshots, and provider-specific sandbox evidence.

## Reproduction

`python benchmarks/probe_outbox_revocation_interleavings.py`

`pytest -q tests/test_outbox_revocation_interleavings.py`

No production source, schema, API, dependency, workflow, runtime, provider, credential, delivery, deployment, release, or `main` changes are part of this study. T2 remains BLOCKED. Agent 5 does not merge.
