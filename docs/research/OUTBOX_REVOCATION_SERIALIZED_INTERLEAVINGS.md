# Exhaustive serialized interleavings for Outbox revocation and late outcomes

Status: synthetic finite-state research only. No production store, provider, credential, or delivery endpoint is contacted.

## Question

The existing revocation contract describes the important pairwise orders (claim before/after revoke) and permits a late authenticated result to reconcile the original attempt. This probe checks whether those rules remain coherent when revocation, evidence expiry, duplicate outcomes, conflicting outcomes, and wrong-attempt results are interleaved in every serialized order.

## Model

Eight events are enumerated in all 8! = 40,320 permutations:

- initial claim;
- a later retry-claim attempt;
- capability revocation;
- capability evidence expiry;
- late success for the original attempt;
- late definitive failure for the original attempt;
- duplicate success for the original attempt;
- success carrying a wrong attempt identity.

The model binds accepted outcomes to one immutable attempt ID and claim token. Revocation/expiry disable future claims. If either occurs after claim while the operation is still claimed, the operation becomes unknown. A late outcome can reconcile claimed/unknown only for that original attempt. A duplicate of an already accepted identical outcome is idempotent even after terminal reconciliation; a conflicting terminal outcome and a wrong-attempt result are rejected.

## Safety invariants

Checked after every event in every schedule:

1. At most one attempt is created for the logical operation, including after a second claim event.
2. No terminal outcome is accepted without the original attempt and claim token.
3. At most one distinct terminal outcome is accepted.
4. Unknown is never capability-active.
5. Unknown or terminal reconciliation retains exactly one original attempt.
6. Revocation/expiry never authorizes a new attempt.

The regression suite pins revoke-before-claim, late-success-after-revoke, duplicate idempotence after terminal reconciliation, wrong-attempt rejection, and conflicting-outcome rejection.

## Interpretation

This is exhaustive only over the stated eight-event finite model and its serialization semantics. It does not explore simultaneous database transactions, scheduler fairness, process crashes, storage durability, SQL isolation, network delivery, provider idempotency, or every possible transition. The accepted late result is modeled as already authenticated and correctly scoped; authentication and scope verification remain external prerequisites.

A passing result demonstrates internal consistency of this abstract transition contract, not production Outbox acceptance. Real-store acceptance must still use independent connections/processes, fault injection, complete operation/attempt/event snapshots, and provider-specific sandbox evidence.

## Reproduction

`python benchmarks/probe_outbox_revocation_interleavings.py`

`pytest -q tests/test_outbox_revocation_interleavings.py`

No production source, schema, API, dependency, workflow, runtime, provider, credential, delivery, deployment, release, or `main` changes are part of this study. T2 remains BLOCKED. Agent 5 does not merge.
