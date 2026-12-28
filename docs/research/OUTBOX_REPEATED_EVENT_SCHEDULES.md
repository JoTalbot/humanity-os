# Repeated Outbox event schedules: bounded multiset exploration

Status: research-only finite-state model. It is not a production-store, worker, provider, or delivery acceptance test.

## Research question

The existing capability-revocation probe checks a small set of hand-selected transitions. The R233 interleaving study enumerates permutations of a fixed event set. Real event delivery is not unique: workers retry claims, receivers repeat the same receipt, and stale outcomes can arrive after a newer attempt exists. Treating every event as unique can miss duplicate-delivery and cross-attempt interactions.

This probe explores a bounded multiset with repeated event kinds and two explicitly identified attempts.

## Event multiset

The nine-event multiset contains:

- `claim_1` twice: an initial claim and a duplicate claim delivery;
- `revoke` once;
- `expire` once;
- `success_1` twice: a receiver result and its duplicate;
- `failure_1` once: a conflicting terminal result for attempt 1;
- `claim_2` once: a retry candidate;
- `success_2` once: a result for the retry attempt.

There are **90,720 distinct schedules**, computed as `9! / (2! × 2!)`. The enumerator uses a frequency map and emits each multiset permutation once, rather than allocating a factorial-sized set and deduplicating afterward.

## State-machine contract

1. A new claim requires both an active capability and valid authorization evidence.
2. Attempt 2 can be created only after attempt 1 reaches definitive `failed`. An `unknown` result is never retry permission.
3. Revocation disables the capability and changes each in-flight `claimed` attempt to `unknown`. It blocks all later claims.
4. Evidence expiry blocks future claims but does not retroactively cancel an already-authorized in-flight attempt.
5. A late success or definitive failure can reconcile only its named attempt.
6. Redelivery of a claim for an already-created attempt is idempotent: it does not create another attempt, change its state, or re-evaluate authorization. A claim rejected before attempt creation is not remembered as accepted; repeating it remains rejected. Repeating the same terminal result is idempotent, while a conflicting terminal result is rejected.
7. A result for attempt 1 cannot change attempt 2, even if it arrives after the retry was claimed.

## Invariants checked after every event

- No more than two attempts exist.
- Every created attempt records that authorization was valid at claim time.
- Attempt 2 implies attempt 1 was definitively failed.
- Revocation is monotonic and capability remains disabled.
- Evidence expiry does not erase the authorization snapshot for an in-flight attempt.

## Validation

Run:

```bash
python benchmarks/probe_outbox_repeated_event_schedules.py --summary
pytest -q tests/test_outbox_repeated_event_schedules.py
```

The expected multiset schedule count is 90,720. Focused tests cover duplicate enumeration, duplicate claim delivery after an accepted claim, duplicate retry-claim delivery, repeated claims after initial rejection, duplicate receipts, retry eligibility, revoke-vs-expire behavior, stale attempt isolation, and the full enumeration.

## Limits

This is a deterministic, single-process, bounded abstraction. It does not model unbounded retry counts, concurrent database transactions, process crashes, lease expiry, scheduler fairness, HTTP send timing, receiver persistence, cryptographic receipt authentication, real provider idempotency, or actual SQLite locking. It cannot prove production safety or provider acceptance. The two-attempt bound is a deliberate exploration boundary, not a recommended retry policy.

Production Outbox/store/schema/API/worker/provider/delivery/workflow/runtime/credentials/deployment/release are unchanged. No provider calls, replay, dispatch, or external delivery are performed. T2 production Outbox acceptance remains BLOCKED.
