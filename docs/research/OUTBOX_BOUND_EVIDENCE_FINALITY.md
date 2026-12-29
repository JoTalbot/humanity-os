# Authenticated per-attempt timing: integrated finality proof

Decision: close

Status: synthetic research-only composition probe. No provider, production store,
credential, or delivery endpoint is contacted.

## Research question

The existing timing prototype accepts `AttemptWindow` values containing
per-attempt ages and capability bounds. The separate provenance verifier
authenticates capability snapshots and their chain, but it does not bind
transmission timestamps to those snapshots or derive the ages used by the
timing calculation. A caller could therefore verify one chain and separately
supply weaker timing inputs. The components are individually useful but their
composition does not establish that the arithmetic consumed the authenticated
attempt history.

## Integrated model

`research_prototypes/outbox_bound_evidence_finality.py` explores a stricter
composition:

- Each signed immutable attempt binds operation ID, same idempotency key,
  exact scope fingerprint, capability revision, transmission-time interval,
  and all four timing bounds.
- The chain verifier requires independently trusted attempt count and chain
  head, stable identity/scope, contiguous indexes, nondecreasing transmission-time lower bounds,
  valid HMACs, and an intact digest chain. Truncation, substitution, and
  out-of-order signed timestamps fail closed.
- The finality function accepts a bounded lookup-time interval, not caller
  supplied per-attempt ages. It derives each conservative age as
  `lookup_time_lower - transmitted_at_upper_i`.
- Each attempt must independently clear its own commit + replication + clock
  uncertainty + safety margin horizon.
- Receipt retention is checked against
  `lookup_time_upper - transmitted_at_lower_0`, preserving the earliest
  possible first-transmission origin.

For attempt `i`:

`age_lower_i = lookup_time_lower - transmitted_at_upper_i`

`H_i = D_commit_i + L_replica_i + U_clock_i + M_safety_i`

Replay is blocked while any `age_lower_i < H_i`. Even after all attempts
clear finality, same-key replay is blocked once the first-attempt age upper
bound reaches the guaranteed minimum receipt-retention cutoff.

## Counterexample

The synthetic chain signs attempt 0 at time interval [100,101] with a 34s
horizon and attempt 1 at [120,121] with a 5s horizon. A lookup at [125,126]
derives conservative ages 24s and 4s. The newer attempt has a derived lower age of 4s against a 5s horizon, while
the older attempt has a derived lower age of 24s against a 34s horizon. The
older attempt therefore blocks replay for another 10s. A caller-supplied short
bound or age cannot override the signed values.

## Trust boundary and limitations

- HMAC is meaningful only when the signing key is held by a trusted adapter;
  it does not prove the adapter observed a real transmission.
- Attempt records and independently trusted count/head must be committed
  atomically before transport. This prototype does not implement a database
  transaction, fsync, key rotation, or crash recovery.
- Lookup-time bounds must come from a trusted clock source with justified
  uncertainty; this model accepts them as input and does not attest them.
- Authentication, exact lookup identity/scope, consistency guarantees, and
  provider receipt-retention contracts remain prerequisites from the existing
  negative-lookup model.
- A negative result is assumed already authenticated and exact-scope-bound.
  No provider-specific bounds are asserted and no exactly-once guarantee follows.
- The result is a policy research artifact only; no production runtime, schema,
  API, worker, retry policy, or delivery behavior changes.

## Reproduction

```bash
python research_prototypes/outbox_bound_evidence_finality.py
pytest -q tests/test_outbox_bound_evidence_finality.py
```

The research should remain closed until an implementation proposal supplies
trusted adapter provenance, atomic durable completeness, clock attestation,
provider-specific contracts, and fault-injected storage/transport evidence.

## Agent 5 follow-up — strict attempt-index type validation (2026-12-29)

A verifier edge case accepted a float attempt index such as 0.0: Python equality treats it as equal to integer 0, and the previous verifier only excluded booleans. A record with a correctly recomputed research HMAC could therefore pass the sequence check despite violating the integer wire contract.

The verifier now applies the same strict non-negative integer validator used for timestamps and durations before comparing the index to its expected position. A regression constructs a correctly authenticated record whose index is 0.0; verification must fail closed with attempt_sequence_invalid. This is a synthetic malformed-record regression, not evidence of a production exploit or a claim about trusted key custody.
