# Anchored coordinator multi-attempt retry boundary

Decision: close

**Decision:** keep the research coordinator single-attempt and fail closed when its
journal contains more than one transmission attempt. Do not infer that the
negative-lookup timing probe authorizes the coordinator to append or dispatch a
later attempt.

## Why this boundary matters

The negative-lookup finality model uses two distinct clocks when retries exist:

- finality is measured from the latest possible transmission;
- receipt-retention expiry is measured from the earliest possible transmission.

That model is a policy calculation over caller-supplied evidence. It does not
provide trusted provider evidence, durable per-attempt transmission records,
or an implementation of provider reconciliation. The anchored coordinator
therefore intentionally does not consume the model's `proven_not_applied`
result as an automatic retry authorization.

## Regression added

`tests/test_outbox_anchored_receiver_coordinator.py::test_multiple_attempt_history_requires_reconciliation_before_receiver_call`
constructs a valid two-record journal using the same operation key and request
digest, then invokes the coordinator. The expected result is
`multiple_attempts_require_provider_reconciliation`.

The test asserts:

- both immutable attempt records remain present and verifiable;
- the external anchor is not advanced;
- the fake receiver records no synthetic effect.

This guards the fail-closed boundary against a future refactor accidentally
sending a multi-attempt history to the receiver without a reconciliation
protocol.

## Limits

This is synthetic local research. The anchor is in-memory, the receiver is
SQLite, and no provider, credentials, production store, or delivery endpoint is
contacted. The test does not establish provider consistency, remote CAS,
multi-host safety, exactly-once delivery, or production retry safety. No
production Outbox behavior changes.

Run the focused regression with:

```sh
pytest -q tests/test_outbox_anchored_receiver_coordinator.py
```

## Closed-interval ordering refinement

Authenticated transmission timestamps are represented as closed intervals
`[lower, upper]`. A later attempt is ordered after its predecessor only when
its lower bound is **strictly greater** than the predecessor's upper bound.
Equality is still an intersection at the shared endpoint: both attempts may
have occurred at that same represented instant, so strict order is not proven.
The timing verifier therefore rejects touching intervals with
`attempt_time_interval_overlap`, just as it rejects intervals with a
non-empty overlap. A dedicated regression covers
`[100, 110]` followed by `[110, 120]`.

This is a conservative property of the synthetic interval model; it does not
establish a trustworthy wall clock or provider-side ordering.


## Chain-wide horizon in uncertain lookup decisions

The classifier's `maximum_required_age_seconds` is a chain-wide summary, not
a summary of only the attempts processed before an early-return condition.
Compute it from every authenticated attempt before evaluating lookup-time
position. In particular, when the lookup interval overlaps a later attempt's
transmission interval, that attempt and all subsequent attempts remain
temporally blocking, but their signed finality horizons still contribute to
the reported maximum. This avoids returning a deceptively small diagnostic
bound simply because temporal classification stopped early.

Regression: `test_lookup_overlap_reports_maximum_horizon_across_entire_chain`
uses a 4-second first-attempt horizon and a 20-second overlapping second
attempt; the fail-closed decision must report 20 seconds.

## Lookup/transmission endpoint equality

The lookup-time interval is also treated as closed. If its lower endpoint
exactly equals an attempt's upper transmission endpoint, the two intervals
share a possible instant; this is not proof that the lookup happened after the
transmission. The classifier therefore requires a strictly positive minimum
age (`lookup_lower - transmission_upper > 0`) before evaluating that attempt's
finality horizon. Equality returns `lookup_time_overlaps_attempt_interval`
and remains blocking, even when the signed finality horizon is zero.

Regression: `test_lookup_touching_closed_transmission_endpoint_fails_closed`
uses transmission `[100, 110]` and lookup `[110, 111]`; it must not authorize
replay.
