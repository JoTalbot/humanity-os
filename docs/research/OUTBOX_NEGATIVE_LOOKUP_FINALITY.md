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

### Positive evidence is a separate path

An authenticated exact receipt whose provider/account/region/endpoint/side-effect scope and immutable envelope digest match reconciles the original operation as `delivered_reconciled`. This is positive evidence, not an inference from absence. It therefore does **not** depend on the consistency metadata used to interpret a negative `not_found` lookup, nor on a still-valid negative-lookup retention window. Authentication and exact scope remain mandatory. A conflicting receipt remains a manual-review outcome; neither conflict nor unavailable lookup authorizes replay.

## Model states

| Evidence | Result | Replay same key |
|---|---|---|
| Authenticated exact-scope exact receipt | `delivered_reconciled` | No |
| Conflicting receipt | `receipt_conflict` | No |
| Lookup unavailable | `lookup_unavailable` | No |
| Lookup unauthenticated or wrong provider scope | `lookup_unauthenticated` / `lookup_scope_mismatch` | No |
| Negative lookup, consistency unknown | `negative_not_authoritative` | No |
| Negative lookup before finality horizon | `negative_not_final` | No |
| Negative lookup at/after possible receipt expiry | `negative_after_retention` | No |
| Missing minimum receipt retention | `receipt_retention_unknown` | No |
| Negative lookup after finality but before guaranteed expiry | `proven_not_applied` | Yes, same key only |

## Acceptance scenarios

The focused regression suite covers: exact receipt with unknown and unrecognized consistency metadata; authentication and exact-scope requirements for positive evidence; negative consistency fail-closed behavior; finality at the exact lower-bound threshold; a lower-bound just before that threshold; upper-bound crossing of receipt expiry; missing receipt-retention guarantee; conflicting/unavailable lookup results; invalid age intervals; negative durations; booleans masquerading as integers; and inconsistent linearizable/replication declarations.

## Limitations

- This is a policy model, not proof that any provider publishes the required bounds.
- `D_commit`, `L_replica`, clock uncertainty, and minimum receipt visibility must be documented and independently verified for the exact provider, account, region, endpoint, and side-effect type.
- If a request can remain in flight indefinitely, if the provider can evict receipts early, or if a lookup can read an unboundedly stale replica, the model must return no safe retry window.
- Production acceptance still requires fault-injected receiver/store tests and provider sandbox evidence. No production Outbox implementation or external-delivery approval follows from this research.
