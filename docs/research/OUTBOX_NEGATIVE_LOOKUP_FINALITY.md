# Receiver negative-lookup finality and safe retry boundary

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

A negative lookup can prove non-acceptance only when the lookup is authenticated, bound to the exact provider/account/region/endpoint/side-effect namespace, has a recognized consistency contract, and **both** timing conditions hold:

1. `age_lower >= H_final`: every request that could still commit, and every committed receipt that could still be hidden by bounded lag, must now be observable.
2. `age_upper < T_receipt_min`: an accepted receipt cannot already have expired and disappeared from lookup.

If authentication or scope cannot be proven, the consistency value is unknown, or either timing condition fails, the result remains ambiguous. An unknown/unbounded consistency model or undocumented receipt retention cannot authorize replay. A linearizable lookup has `L_replica = 0`, but it still needs a bound on in-flight request commit delay.

Only the `proven_not_applied` state permits a retry with the **same persisted idempotency key**. It never permits minting a new key.

## Evidence ordering

Authentication and exact provider/account/region/endpoint/side-effect scope are prerequisites for interpreting either positive or negative lookup evidence.

After those checks, classify the lookup result before consulting negative-consistency metadata:

- `exact_receipt` reconciles the original operation as `delivered_reconciled` only when the observed receipt SHA-256 matches the expected immutable-envelope SHA-256. Missing digest evidence becomes `receipt_digest_missing`; malformed digests are rejected; mismatches become `receipt_conflict`. A matching positive receipt remains valid even if negative-lookup consistency is unknown or receipt-retention metadata is absent. Positive receipt evidence is not a claim that a negative result would be authoritative. The model also requires explicit provenance labels: the expected digest must be supplied by the persisted immutable-envelope adapter, and the observed digest by the authenticated, exact-provider/account/region/endpoint/side-effect receipt adapter. Missing or incorrect provenance becomes `receipt_digest_untrusted`. These labels represent a trusted adapter boundary; the synthetic probe does not itself authenticate providers, read production storage, or prove that an adapter is honest. Production code must derive these values from those trusted sources rather than copying caller-supplied digest strings or provenance labels.
- `conflicting_receipt` becomes `receipt_conflict` and requires manual reconciliation; it never authorizes replay.
- `unavailable` becomes `lookup_unavailable`; it never authorizes replay.
- Only `not_found` requires a recognized consistency contract, bounded timing, and guaranteed minimum receipt retention.

This ordering prevents missing or irrelevant negative-lookup metadata from hiding a valid positive receipt, while preserving fail-closed behavior for every negative result.

## Model states

| Evidence | Result | Replay same key |
|---|---|---|
| Exact receipt with matching envelope digest in authenticated exact scope | `delivered_reconciled` | No |
| Exact receipt with missing digest | `receipt_digest_missing` | No |\n| Exact receipt with mismatching digest | `receipt_conflict` | No |
| Exact receipt with untrusted or missing provenance | `receipt_digest_untrusted` | No |
| Conflicting receipt in authenticated exact scope | `receipt_conflict` | No |
| Lookup unavailable | `lookup_unavailable` | No |
| Lookup unauthenticated or wrong provider scope | `lookup_unauthenticated` / `lookup_scope_mismatch` | No |
| Negative lookup, consistency unknown | `negative_not_authoritative` | No |
| Negative lookup before finality horizon | `negative_not_final` | No |
| Negative lookup at/after possible receipt expiry | `negative_after_retention` | No |
| Missing minimum receipt retention | `receipt_retention_unknown` | No |
| Negative lookup after finality but before guaranteed expiry | `proven_not_applied` | Yes, same key only |

## Acceptance scenarios

The focused regression suite covers: finality at the exact lower-bound threshold; a lower-bound just before that threshold; upper-bound crossing of receipt expiry; unknown consistency; missing receipt-retention guarantee; exact/conflicting/unavailable lookup results; matching, mismatching, missing and malformed receipt-digest evidence; missing expected-envelope digest; trusted and untrusted digest provenance; exact receipt with unknown consistency and absent retention; unauthenticated and wrong-scope lookups; invalid consistency values; invalid age intervals; negative durations; booleans masquerading as integers; and inconsistent linearizable/replication declarations.

## Limitations

- This is a policy model, not proof that any provider publishes the required bounds.
- `D_commit`, `L_replica`, clock uncertainty, and minimum receipt visibility must be documented and independently verified for the exact provider, account, region, endpoint, and side-effect type.
- If a request can remain in flight indefinitely, if the provider can evict receipts early, or if a lookup can read an unboundedly stale replica, the model must return no safe retry window.
- Production acceptance still requires fault-injected receiver/store tests and provider sandbox evidence. No production Outbox implementation or external-delivery approval follows from this research.
