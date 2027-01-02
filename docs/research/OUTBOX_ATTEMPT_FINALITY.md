# Outbox negative-lookup finality across overlapping attempts

Decision: close

Close this synthetic timing investigation with the per-attempt finality constraint documented below. Do not change production delivery or retry behavior from this prototype alone. Reopen implementation work only after authenticated, durable per-attempt evidence and provider-specific timing/retention contracts are independently established.

Status: synthetic research-only timing model. No provider, production store,
credential, or delivery endpoint is contacted.

## Question

Can a negative lookup be treated as final by considering only the latest retry
attempt when earlier transmissions were made under different provider or
operational bounds?

Not necessarily. A capability revision may tighten the declared maximum
in-flight commit delay for a later attempt, while an earlier request remains
in flight under its original, longer bound. A latest-attempt-only calculation
can therefore authorize replay while an older attempt can still commit.

## Model

Persist an immutable timing snapshot for every transmission attempt:

- conservative lower bound on that attempt's age at lookup time;
- maximum in-flight commit delay applicable to that attempt;
- maximum lookup replication lag applicable to that attempt;
- clock uncertainty and explicit safety margin.

For attempt `i`, its required age is:

`H_i = D_commit_i + L_replica_i + U_clock_i + M_safety_i`

A negative lookup is not final until **every** attempt satisfies
`age_lower_i >= H_i`. The remaining wait is the maximum positive deficit
`max(0, H_i - age_lower_i)` across attempts. Do not overwrite an older
attempt's bounds with a newer capability snapshot.

The independent receipt-expiry condition remains anchored to the earliest
possible first transmission: `age_upper_first < T_receipt_min`. If that
minimum retention guarantee is absent, unbounded, or already crossed, the
model must not authorize replay.

This probe isolates timing aggregation; the existing
`probe_outbox_negative_lookup_finality.py` remains responsible for modeling
authentication, key/scope binding, consistency classification, and
receipt-evidence ordering. Neither probe establishes trusted adapter
provenance or provider contract truth.

## Counterexample

Suppose the first attempt has a 34-second required age (30 seconds commit
bound + 2 seconds lookup lag + 1 second clock uncertainty + 1 second margin).
A later retry has a tightened 5-second required age. At lookup time, the
older attempt's conservative age is 20 seconds and the newer attempt's is
9 seconds. A latest-attempt-only check passes the newer 5-second bound, but
the older attempt still has 14 seconds of remaining wait. The correct result
is `negative_not_final`.

## Reproduction

Run:

```bash
python benchmarks/probe_outbox_attempt_finality.py
pytest -q tests/test_outbox_attempt_finality.py
```

## Limits and adoption gates

- This is a deterministic policy model, not a provider test or production
  Outbox implementation.
- It assumes attempt-age lower bounds and per-attempt capability bounds are
  already authenticated, durably persisted, and correctly scoped. It does not
  prove those prerequisites.
- It does not model provider-specific idempotency-key semantics, receipt
  authenticity, process crashes, transaction races, or network behavior.
- Production adoption requires immutable per-attempt evidence persisted before
  transmission, provider-specific contract verification, fault-injected store
  tests, and independent security review.
- No production runtime, schema, API, worker, retry policy, or delivery
  behavior is changed by this research artifact.
