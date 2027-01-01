# Receiver negative-lookup finality and safe retry boundary

Decision: close — retain same-key retry semantics and require latest-attempt finality evidence; no production behavior change.

Status: synthetic research only. No provider, production store, credential, or delivery endpoint is contacted.

## Question

When does an authenticated receiver response of `not_found` prove that an ambiguous request did not create a remote effect, rather than merely showing that the lookup path has not observed it yet?

A negative lookup is safe evidence only when both delayed writes and stale reads are bounded, and the receipt cannot already have expired.

## Conservative proof conditions

Represent elapsed time since the **earliest possible first transmission** as a closed interval `[age_lower, age_upper]`. Never reset the origin on retry, worker restart, lease renewal, or lookup.

For a bounded-staleness lookup, define:

- `D_commit`: maximum time from request transmission to any possible receiver commit;
- `L_replica`: maximum lag before the lookup view reflects a committed receipt;
- `U_clock`: justified clock uncertainty;
- `M_safety`: additional operational margin;
- `T_receipt_min`: guaranteed minimum period for which an accepted receipt remains lookup-visible.

The conservative finality horizon is:

`H_final = D_commit + L_replica + U_clock + M_safety`

A negative lookup can prove non-acceptance only when the lookup is authenticated, explicitly bound to the persisted idempotency key and exact provider/account/region/endpoint/side-effect namespace, has a recognized consistency contract, and **both** timing conditions hold:

1. `age_lower >= H_final`: every request that could still commit, and every committed receipt that could still be hidden by bounded lag, must now be observable.
2. `age_upper < T_receipt_min`: an accepted receipt cannot already have expired and disappeared from lookup.

If authentication, key identity, or scope cannot be proven, the consistency value is unknown, or either timing condition fails, the result remains ambiguous. A boolean such as `scope_matches=true` is not sufficient evidence: the model compares the persisted operation key and scope fingerprint with the key and scope used by the lookup. An unknown/unbounded consistency model or undocumented receipt retention cannot authorize replay. A linearizable lookup has `L_replica = 0`, but it still needs a bound on in-flight request commit delay.

Only the `proven_not_applied` state permits a retry with the **same persisted idempotency key**. It never permits minting a new key.

## Evidence ordering

Authentication and exact provider/account/region/endpoint/side-effect scope are prerequisites for interpreting either positive or negative lookup evidence. The model requires the queried idempotency key to equal the persisted operation key and the lookup scope fingerprint to equal the persisted scope fingerprint. Missing identity values or mismatches fail closed before positive or negative result classification. These caller-supplied model fields are not themselves proof of trusted adapter provenance.

After those checks, classify the lookup result before consulting negative-consistency metadata:

- `exact_receipt` is **not** reconciled by this synthetic model. `LookupEvidence` is a caller-constructed dataclass, so its digest strings have no trusted provenance binding them to persisted envelope bytes or an authenticated receipt payload. Missing/malformed digests yield `receipt_unverified`; mismatches yield `receipt_payload_mismatch`; even matching caller-supplied digests yield `receipt_digest_match_unverified` and require manual review. No digest equality in this model authorizes a `delivered_reconciled` claim. Positive receipt evidence remains independent of negative-lookup consistency and retention, but must be validated by a trusted adapter outside this probe.
- `conflicting_receipt` becomes `receipt_conflict` and requires manual reconciliation; it never authorizes replay.
- `unavailable` becomes `lookup_unavailable`; it never authorizes replay.
- Only `not_found` requires a recognized consistency contract, bounded timing, and guaranteed minimum receipt retention.

This ordering prevents missing or irrelevant negative-lookup metadata from hiding a valid positive receipt, while preserving fail-closed behavior for every negative result.

## Model states

| Evidence | Result | Replay same key |
|---|---|---|
| Exact receipt without trusted digest provenance | `receipt_unverified` / `receipt_digest_match_unverified` | No |
| Conflicting receipt in authenticated exact scope | `receipt_conflict` | No |
| Lookup unavailable | `lookup_unavailable` | No |
| Lookup unauthenticated, key unbound/mismatched, or scope unbound/mismatched | `lookup_unauthenticated` / `lookup_key_unbound` / `lookup_key_mismatch` / `lookup_scope_unbound` / `lookup_scope_mismatch` | No |
| Negative lookup, consistency unknown | `negative_not_authoritative` | No |
| Negative lookup before finality horizon | `negative_not_final` | No |
| Negative lookup at/after possible receipt expiry | `negative_after_retention` | No |
| Missing minimum receipt retention | `receipt_retention_unknown` | No |
| Negative lookup after finality but before guaranteed expiry | `proven_not_applied` | Yes, same key only |

## Acceptance scenarios

The focused regression suite covers: finality at the exact lower-bound threshold; a lower-bound just before that threshold; upper-bound crossing of receipt expiry; unknown consistency; missing receipt-retention guarantee; conflicting/unavailable lookup results; exact receipt with missing, malformed, mismatching, and caller-controlled matching digests; exact receipt with unknown consistency and absent retention; unauthenticated, missing/mismatched idempotency-key bindings, missing/mismatched scope fingerprints, and positive receipts with mismatched key bindings; invalid consistency values; invalid age intervals; negative durations; booleans masquerading as integers; and inconsistent linearizable/replication declarations.

## Limitations

- The identity, authentication, fingerprint, and digest fields are caller-supplied model inputs. Equality checks do not establish trusted adapter provenance, prove that a real lookup occurred, or authenticate a provider receipt.
- This probe deliberately does not establish digest provenance. The two digest fields are ordinary caller-supplied values; equal values can be fabricated and therefore produce only `receipt_digest_match_unverified`, never `delivered_reconciled`. A future trusted adapter must independently load the immutable persisted envelope, authenticate and exact-scope-check the receipt, derive both digests from the actual bytes, and pass a provenance-bearing result that callers cannot construct directly.
The focused regression suite covers: finality at the exact lower-bound threshold; a lower-bound just before that threshold; upper-bound crossing of receipt expiry; unknown consistency; missing receipt-retention guarantee; conflicting/unavailable lookup results; exact receipt with missing, malformed, mismatching, and caller-controlled matching digests; exact receipt with unknown consistency and absent retention; unauthenticated lookups, missing/mismatched persisted keys and scopes, and positive receipts with wrong keys; invalid consistency values; invalid age intervals; negative durations; booleans masquerading as integers; and inconsistent linearizable/replication declarations.


- This probe deliberately does not establish digest provenance. The identity and two digest fields are ordinary caller-supplied values; equal values can be fabricated and therefore produce only `receipt_digest_match_unverified`, never `delivered_reconciled`. A future trusted adapter must independently load the immutable persisted envelope, authenticate and exact-scope-check the receipt, derive both digests from the actual bytes, and pass a provenance-bearing result that callers cannot construct directly.
- This is a policy model, not proof that any provider publishes the required bounds.
- `D_commit`, `L_replica`, clock uncertainty, and minimum receipt visibility must be documented and independently verified for the exact provider, account, region, endpoint, and side-effect type.
- If a request can remain in flight indefinitely, if the provider can evict receipts early, or if a lookup can read an unboundedly stale replica, the model must return no safe retry window.
- Production acceptance still requires fault-injected receiver/store tests and provider sandbox evidence. No production Outbox implementation or external-delivery approval follows from this research.

## Retry-attempt finality correction (2026-12-28)

The original single-age formulation is valid only when there is one possible
transmission, or when the supplied age lower bound is already conservative for
the latest possible transmission. It is not sufficient to anchor finality
solely to the first attempt when a later retry may still be in flight.

Keep two independent age origins:

- **Finality:** use the youngest possible age of the latest transmission
  (`latest_attempt_age_lower_bound_seconds`). A negative lookup is not final
  until this lower bound reaches
  `D_commit + L_replica + U_clock + M_safety`.
- **Retention:** continue using the oldest operation's age upper bound
  (`age_upper_bound_seconds`) against `T_receipt_min`. The receipt can expire
  relative to the first accepted attempt; retries must not reset this clock.

The synthetic probe now accepts `transmission_attempt_count` and
`latest_attempt_age_lower_bound_seconds`. For multiple attempts, a missing
latest-attempt bound fails closed as `negative_not_final`. The default count of
one preserves the original single-attempt scenarios. The caller must derive
the latest-attempt bound from durable per-attempt transmission evidence; this
probe does not invent or persist that evidence.

The first-attempt interval and latest-attempt lower bound are independently
conservative measurements. Do not compare their lower endpoints as if they
were exact timestamps: a latest-attempt lower bound can exceed the first
interval's lower bound while still admitting a valid ordering of actual
transmission times. The probe therefore validates each bound's own type/range
and uses the latest-attempt lower bound for finality, while retaining the
first-attempt upper bound for expiry. It does not claim to prove chronological
ordering from incomplete intervals; durable per-attempt evidence must establish
that ordering at the adapter boundary.

### Two-attempt regression

With `D_commit=5s`, `L_replica=3s`, `U_clock=1s`, and `M_safety=1s`,
`H_final=10s`:

| Time | Attempt 1 age | Attempt 2 age | Expected classification |
|---|---:|---:|---|
| t=12 | 12s | 1s | `negative_not_final` |
| t=21 | 21s | 10s | `proven_not_applied`, if receipt retention remains valid |
| t=60 | 60s | 49s | `negative_after_retention` |

All retries retain the same persisted idempotency key. The model's
`proven_not_applied` remains a policy decision based on assumed bounds, not
proof that a provider actually honors them. No provider, production store, or
delivery endpoint is contacted; no production Outbox behavior is changed.

Run the focused regression suite with:

```sh
pytest -q tests/test_outbox_negative_lookup_finality.py
python benchmarks/probe_outbox_negative_lookup_finality.py
```
