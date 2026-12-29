# Deriving conservative Outbox attempt-age bounds

Decision: close

The probe resolves the open research question by deriving separate conservative age origins from per-attempt send-start intervals. Retain this as a deterministic research utility and regression fixture; do not promote it into production dispatch or retry authorization without an independently durable, authentic, complete journal and a justified clock model.

Status: research-only deterministic helper. No production store, provider, or delivery endpoint is contacted.

## Why this helper exists
Negative-lookup finality has two different clock origins:
- finality uses the youngest possible age of the latest transmission attempt;
- receipt-retention expiry uses the oldest possible age of the first attempt.

The policy probe accepts these values but does not derive them. A caller must not substitute the first attempt's age for the latest attempt's age after a retry, and must not reset the first-attempt retention origin on retry.

## Input contract
Each durable send-start record is a closed interval [earliest_ns, latest_ns] in one monotonic clock domain. Current time is also an interval [now_earliest_ns, now_latest_ns] in that same domain. Attempt numbers are contiguous from one, and attempt windows are nondecreasing in attempt order.

For attempt 1 with send window [s1-, s1+]:
- first-attempt youngest age: now_earliest - s1+;
- first-attempt oldest age: now_latest - s1-.

For the latest possible transmission across all attempts:
- latest-attempt youngest age: now_earliest - max(si+).

These conservative interval operations widen uncertainty; they never average it away. The helper rejects missing attempts, gaps/reordering, malformed intervals, future sends relative to the earliest current-time bound, and non-integer values (including booleans).

## Example
At current-time interval [21.0s, 21.2s], with attempt windows [0.0s, 0.1s] and [10.0s, 10.2s]:
- first-attempt age is [20.9s, 21.2s];
- latest-attempt youngest age is 10.8s.

With a 10-second finality horizon, finality may pass because 10.8s >= 10s. Retention must still compare the first-attempt upper age (21.2s) with the provider's guaranteed minimum receipt-retention period.

## Critical limitations
This helper does not create durable evidence. It assumes the caller has already loaded an authentic, complete, append-only attempt journal and can justify that each interval bounds the actual start of possible transmission. A journal marker committed before transport begins is a conservative send-may-have-started point; it is not proof that bytes reached a provider.

If a process can send before committing the marker, if timestamps cross clock domains, if a host clock can move backwards, or if a journal can be truncated or rolled back, the derived values are not trustworthy and replay must remain blocked. Cross-host clocks require an independently justified synchronization/uncertainty model and are outside this prototype.

The helper does not decide whether retries are permitted. Only the existing negative-lookup policy classifier may authorize a same-key retry. No production code or provider adapter is changed.

## Reproduction
    pytest -q tests/test_outbox_attempt_age_bounds.py
    python benchmarks/derive_outbox_attempt_age_bounds.py
