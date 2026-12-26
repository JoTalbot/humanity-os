# Outbox receiver receipt retention and expired ambiguity

Status: synthetic policy research only. No provider, production store, credentials, or delivery endpoint is contacted.

## Question

What can the sender conclude when an operation has an ambiguous remote outcome but the receiver's idempotency receipt may have expired?

## Retention envelope

The probe defines a conservative minimum retention horizon as:

`retry_window + recovery_outage + operator_reconciliation + clock_skew_margin`

The terms are added as a serial upper bound. A provider-specific implementation may use a tighter bound only when overlap between windows is demonstrated and documented. Retention must be measured from the receiver's acceptance/receipt creation point, not merely from the sender's first attempt.

The configured provider retention is compared with this minimum. A shorter retention creates a gap in which a previously accepted operation may have lost its lookup record before reconciliation finishes.

## Interval-based age semantics

Elapsed age is represented as a closed interval `[age_lower, age_upper]`, not a single upper-bound estimate.

- If `age_upper < threshold`, the age is definitely below the threshold.
- If `age_lower >= threshold`, the age is definitely at or beyond the threshold.
- If `age_lower < threshold <= age_upper`, the interval straddles the threshold and the threshold crossing is only possible, not proven.

Therefore `retention_gap` and `expired_unknown` require the **lower** age bound to reach their respective thresholds. An upper bound crossing a threshold leaves a negative lookup `not_found_still_ambiguous`. This avoids turning uncertainty into a false statement of expiry.

For an insufficient provider TTL, `retention_gap` is definite only once the lower age bound reaches the provider retention while remaining below the required operational horizon. Once the lower bound reaches the required horizon, classify as `expired_unknown`.

## Fail-closed lookup outcomes

| Lookup result | Age evidence | Interpretation | Automatic replay |
|---|---|---|---|
| Exact receipt and envelope match | Any | Original operation can be reconciled as delivered | Never |
| Receipt exists but digest/scope differs | Any | Evidence conflict | Never |
| No receipt | Lower bound below thresholds or interval straddles one | Absence is not proof of non-acceptance; expiry is not established | Never |
| No receipt | Lower bound reaches provider TTL, but required horizon is longer | Definite retention gap | Never |
| No receipt | Lower bound reaches required horizon | Outcome remains unknown; escalate/manual resolution | Never |
| Lookup unavailable | Any | No new evidence | Never |

| Lookup result | Interpretation | Automatic replay |
|---|---|---|
| Exact receipt and envelope match | Original operation can be reconciled as delivered | Never |
| Receipt exists but digest/scope differs | Evidence conflict | Never |
| No receipt while within retention | Absence is not proof of non-acceptance | Never |
| No receipt after an insufficient retention window | Receipt may have expired before recovery | Never |
| No receipt after the required horizon | Outcome remains unknown; escalate/manual resolution | Never |
| Lookup unavailable | No new evidence | Never |

This is deliberately conservative: even an expired lookup record does not prove that the remote side effect did not happen. The model therefore never turns `unknown` into `pending` and never authorizes replay from a negative or unavailable lookup. A provider contract may support a separate safe retry protocol, but it must be proven independently and is outside this probe.

## Production acceptance checklist

For every provider/account/destination contract, establish:

- idempotency namespace and whether it is scoped by provider, account, tenant, or destination;
- receipt retention start point, minimum duration, expiry semantics, and consistency guarantees;
- maximum retry, outage recovery, and operator reconciliation windows, including clock-skew margin;
- source and confidence of both elapsed-age bounds;

- whether lookup can return a stable receipt after retries, replication lag, and failover;
- behavior when a receipt expires while the sender remains `unknown`;
- an explicit owner-approved manual-resolution path that does not silently replay;
- tests proving no expired or unavailable lookup changes `unknown` to `pending`.

The additive horizon is a conservative planning bound, not a claim about any real provider's retention. Synthetic SQLite or pure policy tests do not establish provider behavior, production-store correctness, or T2 acceptance.

T2 production Outbox acceptance remains BLOCKED until real-store implementation, provider-specific sandbox evidence, independent review, and explicit owner authorization exist.
