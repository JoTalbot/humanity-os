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

A negative lookup can prove non-acceptance only when the lookup is authenticated, explicitly bound to the persisted idempotency key and exact provider/account/region/endpoint/side-effect namespace, has a recognized consistency contract, and **both** timing conditions hold:

1. `age_lower >= H_final`: every request that could still commit, and every committed receipt that could still be hidden by bounded lag, must now be observable.
2. `age_upper < T_receipt_min`: an accepted receipt cannot already have expired and disappeared from lookup.

If authentication, key identity, or scope cannot be proven, the consistency value is unknown, or either timing condition fails, the result remains ambiguous. A boolean such as `scope_matches=true` is not sufficient evidence: the model compares the persisted operation key and scope fingerprint with the key and scope used by the lookup. An unknown/unbounded consistency model or undocumented receipt retention cannot authorize replay. A linearizable lookup has `L_replica = 0`, but it still needs a bound on in-flight request commit delay.

Only the `proven_not_applied` state permits a retry with the **same persisted idempotency key**. It never permits minting a new key.

## Evidence ordering

Authentication and exact provider/account/region/endpoint/side-effect scope are prerequisites for interpreting either positive or negative lookup evidence.

After those checks, classify the lookup result before consulting negative-consistency metadata:

- `exact_receipt` reconciles the original operation as `delivered_reconciled` only when the expected immutable-envelope digest and observed receipt digest are both canonical lowercase SHA-256 values and match. Missing, malformed, or mismatching digests fail closed as `receipt_digest_unverified` / `receipt_digest_mismatch`, even if negative-lookup consistency is unknown or receipt-retention metadata is absent. Positive receipt evidence is not a claim that a negative result would be authoritative.
- `conflicting_receipt` becomes `receipt_conflict` and requires manual reconciliation; it never authorizes replay.
- `unavailable` becomes `lookup_unavailable`; it never authorizes replay.
- Only `not_found` requires a recognized consistency contract, bounded timing, and guaranteed minimum receipt retention.

This ordering prevents missing or irrelevant negative-lookup metadata from hiding a valid positive receipt, while preserving fail-closed behavior for every negative result.

## Model states

| Evidence | Result | Replay same key |
|---|---|---|
| Exact receipt in authenticated exact scope with matching envelope/receipt digest | `delivered_reconciled` | No |
| Exact receipt with missing/malformed or mismatching digest | `receipt_digest_unverified` / `receipt_digest_mismatch` | No |
| Conflicting receipt in authenticated exact scope | `receipt_conflict` | No |
| Lookup unavailable | `lookup_unavailable` | No |
| Lookup unauthenticated, key unbound/mismatched, or scope unbound/mismatched | `lookup_unauthenticated` / `lookup_key_unbound` / `lookup_key_mismatch` / `lookup_scope_unbound` / `lookup_scope_mismatch` | No |
| Negative lookup, consistency unknown | `negative_not_authoritative` | No |
| Negative lookup before finality horizon | `negative_not_final` | No |
| Negative lookup at/after possible receipt expiry | `negative_after_retention` | No |
| Missing minimum receipt retention | `receipt_retention_unknown` | No |
| Negative lookup after finality but before guaranteed expiry | `proven_not_applied` | Yes, same key only |

## Acceptance scenarios

The focused regression suite covers: finality at the exact lower-bound threshold; a lower-bound just before that threshold; upper-bound crossing of receipt expiry; unknown consistency; missing receipt-retention guarantee; exact/conflicting/unavailable lookup results; exact receipt with unknown consistency and absent retention, matching/missing/malformed/mismatching envelope-to-receipt digests; unauthenticated, missing/mismatched idempotency-key bindings, missing/mismatched scope fingerprints, and positive receipts with mismatched key bindings; invalid consistency values; invalid age intervals; negative durations; booleans masquerading as integers; and inconsistent linearizable/replication declarations.

## Limitations

- This is a policy model, not proof that any provider publishes the required bounds.
- `D_commit`, `L_replica`, clock uncertainty, and minimum receipt visibility must be documented and independently verified for the exact provider, account, region, endpoint, and side-effect type.
- The identity, authentication, fingerprint, and digest fields are caller-supplied model inputs. Equality checks do not establish trusted adapter provenance, prove that a real lookup executed, or authenticate a provider receipt. A production adapter must independently load and hash the persisted immutable envelope, and derive the observed digest from an authenticated receipt in the exact provider/account/region/endpoint/side-effect scope. The synthetic digest comparison is a fail-closed policy guard, not proof of that trusted boundary.
- If a request can remain in flight indefinitely, if the provider can evict receipts early, or if a lookup can read an unboundedly stale replica, the model must return no safe retry window.
- Production acceptance still requires fault-injected receiver/store tests and provider sandbox evidence. No production Outbox implementation or external-delivery approval follows from this research.
