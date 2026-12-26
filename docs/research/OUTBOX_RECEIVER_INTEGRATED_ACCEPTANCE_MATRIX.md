# Receiver idempotency: integrated production acceptance matrix

Status: research-only synthesis. This document combines the receiver crash-recovery, account/tenant namespace, and retention-horizon probes. It does not implement or authorize production delivery.

## Decision summary

Safe reconciliation requires all three contracts to hold simultaneously:

1. **Identity and scope:** the sender and receiver agree on the provider-defined idempotency namespace, and the receipt is bound to the exact immutable operation envelope.
2. **Crash recovery:** a receiver commit followed by a sender crash is reconciled from the original receipt, without sending again.
3. **Retention and lookup:** the original receipt remains retrievable and authoritative for the entire conservative reconciliation horizon.

Passing any one or two contracts is insufficient. A stable key without scope can accept evidence from the wrong account/tenant; correct scope without retention can permit a second effect after expiry; retention without authenticated, consistent lookup cannot resolve an ambiguous send.

The resulting rule is strict: **a lookup miss, unavailable lookup, scope mismatch, stale result, digest mismatch, uncertain first-send time, or expired guarantee never converts an ambiguous operation to `pending`. It remains `unknown` for independent reconciliation or explicit human resolution.**

## Unified identity contract

Let the provider's documented namespace be `N`. Do not assume that every provider uses the same dimensions. The adapter must explicitly document whether its namespace is global, account-scoped, tenant-scoped, endpoint-scoped, region-scoped, or some documented combination.

The logical lookup identity is:

`(N, idempotency_key)`

The immutable envelope digest must bind at least:

- destination / resource identity;
- operation or side-effect type;
- schema / API version;
- canonical payload bytes or canonical semantic representation;
- any provider-specific fields that change the effect.

The sender persists the namespace, key, digest, operation ID/version, and earliest possible first-send timestamp before crossing the network boundary. The receiver must return a stable receipt for an exact duplicate and reject same-identity/different-digest reuse. A receipt from another namespace is never evidence for this operation.

If the provider's namespace cannot be established from its contract and sandbox evidence, the adapter is not eligible for automatic reconciliation or dispatch.

## Conservative retention calculation

Distinguish three provider guarantees; they are not interchangeable:

1. **Duplicate suppression TTL:** how long a repeated key is prevented from creating another effect.
2. **Receipt lookup retention:** how long an authenticated lookup can return the original receipt and digest.
3. **Key reservation / tombstone retention:** how long the receiver remembers the key after the full receipt is no longer retrievable.

A tombstone may prevent duplicate execution but still be insufficient to reconcile the sender. A lookup record may disappear before duplicate suppression expires, or vice versa. The adapter must measure and document each separately.

Define:

- `T_min`: provider-documented guaranteed minimum retention for the exact capability being relied on;
- `t_first`: earliest possible time the provider could have accepted the first request (not the time the sender noticed a timeout);
- `U_clock`: justified bound on clock uncertainty;
- `M_ops`: additional operational safety margin for scheduling, queueing, failover, and delayed recovery.

Then a conservative reconciliation deadline is:

`t_safe = t_first + T_min - U_clock - M_ops`

Reconciliation using that provider guarantee is permitted only strictly before `t_safe`. At or after the boundary, leave the operation `unknown`. If `t_first` is uncertain, the provider can evict early, the minimum TTL is undocumented, or the lookup guarantee is weaker than the assumed duplicate-suppression guarantee, the usable horizon is zero until stronger evidence exists.

Do not reset `t_first` on a retry, worker restart, lease renewal, or duplicate request unless the provider contract explicitly proves that doing so preserves the original logical operation and cannot extend an unsafe window. A new idempotency key is a new logical operation, not a recovery tactic.

## Integrated acceptance matrix

Every row is required for each provider adapter and each materially different account / region / endpoint class. Capture exact request scope, key, digest, provider request ID, receipt ID, timestamps, lookup result, and observed side-effect count.

| ID | Scenario | Expected durable sender result | Receiver / external effect | Automatic replay |
| --- | --- | --- | --- | --- |
| I-01 | Same key + same digest, same documented namespace, inside guaranteed horizon | Original operation reconciles to original receipt | Exactly one logical effect; stable receipt | No resend needed |
| I-02 | Same key + changed destination, operation type, schema version, or payload | Reject mismatch; preserve original operation | No second effect | No |
| I-03 | Same key text in two provider accounts | Treat as distinct only if provider contract proves account-scoped namespace | Verify each account's own receipt and effect count | No cross-account lookup |
| I-04 | Same key text in two tenants of one account | Treat as distinct only if provider contract proves tenant-scoped namespace | Verify tenant isolation and no cross-tenant receipt visibility | No cross-tenant lookup |
| I-05 | Same key text across regions or endpoints | Follow only documented provider namespace semantics | Verify whether namespace is shared or separate | No assumption-based replay |
| C-01 | Receiver commits; sender crashes before outcome commit | Recover as `unknown`, then reconcile exact original receipt | Exactly one effect | No |
| C-02 | Request may have crossed network; response absent / timeout | `unknown` | Effect may or may not exist | No |
| C-03 | Lookup returns exact namespace + key + digest + stable receipt | Mark original operation delivered, append one reconciliation event | No additional effect | No |
| C-04 | Lookup unavailable, unauthorized, stale, or replica-lagged | Keep `unknown`; record lookup failure separately | No new effect | No |
| C-05 | Lookup returns receipt with wrong namespace or digest | Reject evidence; preserve `unknown`; alert/audit | No new effect | No |
| T-01 | Lookup at `T_min - 1` with all clock/margin conditions satisfied | May reconcile exact receipt | No new effect | No resend |
| T-02 | Lookup exactly at or after conservative deadline | Keep `unknown`; require independent evidence or human resolution | Do not infer absence | No |
| T-03 | Provider forgets key after TTL; same key is submitted again | Sender must not submit it; keep original operation `unknown` | Test fixture may demonstrate second effect, but production path must block it | No |
| T-04 | Provider retains tombstone but no longer returns receipt | Tombstone is not proof of original outcome; keep `unknown` unless contract provides authenticated resolution | Duplicate may be suppressed, but effect remains unresolved | No |
| T-05 | Early eviction / shortened retention under load | Invalidate assumed horizon; fail closed | No retry | No |
| T-06 | First-send timestamp lost or clock uncertainty exceeds margin | Usable reconciliation horizon becomes zero | No retry | No |
| A-01 | Provider account migration, credential rotation, region failover, endpoint/API version change | Require explicit namespace mapping and preserved receipt lookup; otherwise keep `unknown` | No cross-scope inference | No |
| A-02 | Duplicate lookup or duplicate reconciliation event | Idempotent no-op against same immutable operation/attempt | Still one logical effect | No |
| A-03 | Old/superseded worker reports late outcome | Accept only if bound to original attempt and exact captured scope; otherwise reject | No additional effect | No |

### Negative assertions

For every rejection or ambiguous case, assert all of the following against the real store:

- operation remains `unknown` (or the previously established terminal state); it never becomes `pending` merely because evidence is absent;
- no new attempt, claim token, dispatch event, or outbound request is created;
- operation ID/version, namespace, key, digest, and first-send timestamp remain unchanged;
- no event is appended for a rejected state transition, except a separately typed immutable diagnostic/reconciliation-attempt event if the event contract explicitly permits it;
- no cross-workspace, cross-account, or cross-tenant receipt can be read or used to reconcile;
- repeated exact reconciliation is idempotent and does not create duplicate terminal events;
- receiver receipt identity and sender audit events cannot be rewritten or deleted.

## Required evidence package per adapter

A provider adapter is not accepted on documentation claims alone. The evidence package must contain:

1. **Contract record:** provider documentation/version, account class, endpoint, region, namespace definition, minimum duplicate-suppression TTL, receipt-lookup retention, tombstone behavior, early-eviction terms, and error semantics.
2. **Sandbox trace:** separately authorized test account; exact sanitized request/response metadata; stable provider request/receipt IDs; controlled crash injection after receiver commit; exact side-effect count.
3. **Scope proof:** cross-account, cross-tenant, region, and endpoint tests matching the documented namespace; wrong-scope lookup denied.
4. **Digest proof:** same-key semantic drift tests for every digest-bound field.
5. **Time proof:** persisted earliest first-send timestamp, measured clock uncertainty, explicit operational margin, and tests immediately before/at/after the conservative deadline.
6. **Failure proof:** timeout, network partition, lookup outage, stale replica, unauthorized lookup, early eviction, process restart, and provider failover all remain fail-closed.
7. **Store proof:** production-store transaction and race tests with independent connections/processes, immutable operation identity, append-only events, and complete before/after snapshots.
8. **Review and authorization:** independent security/reliability review plus explicit owner authorization for the exact provider/account/region/endpoint/side-effect scope.

Generic CI, synthetic SQLite, a successful HTTP response, or a provider's generic idempotency marketing statement cannot substitute for this evidence.

## Implementation sequencing and stop conditions

- First implement the durable sender identity, immutable event model, and state-transition rules in the real store, with no dispatcher.
- Next prove claim/parent/lease/revocation serialization and crash windows against the real store.
- Then add provider-specific adapter contract records and sandbox-only acceptance. Keep dispatch disabled by default.
- Only after independent review and explicit owner authorization may a separate implementation stage consider operational dispatch. This research does not authorize provider calls, external delivery, replay, deployment, or release.

**Hard stop:** if namespace, receipt lookup, retention, first-send time, or definitive-not-sent semantics are unknown, do not dispatch or replay. Preserve `unknown` and escalate for independent reconciliation.

## Evidence boundaries

This matrix synthesizes the synthetic receiver crash-recovery model, tenant/account scope model, and TTL-expiry model. It is an acceptance design, not proof that any provider implements these guarantees. It does not prove production database isolation, real network behavior, provider authentication/consistency, exactly-once effects, or a safe retry budget. T2 production Outbox acceptance remains **BLOCKED** pending real-store acceptance, provider-specific sandbox evidence, independent review, and explicit owner authorization.


## R217 — current-main revalidation (2026-12-26)

- Rebased the research artifact onto current `main` commit `0caf643e691c5d3f09f1dc496dc643f1f4b83d70`. The nine intervening main commits contain the Documents CSV feature, its UI/browser tests, documentation, and board updates; no Outbox production contract paths changed in that range.
- The integrated matrix remains a research specification, not an implementation or provider guarantee. Its 21 scenarios and fail-closed rules are unchanged.
- The previous CI SUCCESS (`51891038157`) covered the superseded source head `c509017cd6fd74868f395883d70ef040925b48c7` only. It must not be attributed to this current-main revision; exact-head CI is pending.
- No provider sandbox, real-store acceptance, local pytest/Ruff, or production delivery test was run. T2 remains BLOCKED pending real-store evidence, provider-specific sandbox proof, independent review, and explicit owner authorization.

## Canonical envelope digest interoperability

The phrase "canonical payload digest" is not an implementation contract by itself. Two adapters can hash different byte representations of the same logical request, or accidentally treat materially different requests as equivalent. The provider adapter must pin a versioned canonicalization profile before it can claim digest equality.

### Required profile

For JSON-based effects, the adapter contract must specify all of the following:

1. **Input boundary:** identify the exact effect-bearing request fields before serialization. Include destination/resource identity, operation type, schema/API version, and every provider-specific field that can change the effect. Exclude only fields proven not to affect the effect (for example, a trace ID); do not infer this from header names.
2. **Duplicate object keys:** reject duplicate keys during parsing, before constructing a normal map. "Last key wins" behavior is not portable and can make the sender and receiver hash different meanings.
3. **Canonicalization algorithm/version:** use a named, interoperable canonical JSON profile (for example RFC 8785/JCS) or a provider-defined canonical binary format. Persist the profile identifier and version with the operation. A generic `json.dumps(sort_keys=True)` call is not a substitute for a cross-language contract.
4. **Unicode policy:** state whether strings are compared as exact Unicode scalar sequences or normalized under a named normalization form. Do not normalize implicitly at one endpoint only. If JCS is selected, follow its specified string handling rather than adding an unversioned NFC/NFD transformation.
5. **Numbers and types:** specify accepted numeric domain and serialization semantics. Reject non-finite values and unsupported numeric ranges; explicitly test integer/decimal distinctions and negative zero where the chosen profile makes them observable. In languages where booleans are integer subtypes, reject booleans for numeric schema fields unless the schema explicitly permits them.
6. **Arrays and nullability:** preserve array order unless the field's schema explicitly defines a set and a deterministic set-ordering rule. Distinguish absent fields from explicit `null` unless the schema explicitly equates them.
7. **Digest framing:** use domain separation and unambiguous framing. The preimage must bind a fixed protocol tag, canonicalization profile/version, provider namespace identifier, and canonical effect envelope; do not concatenate variable-length strings without lengths or a structured encoding.
8. **Persistence:** persist the canonicalization profile, digest algorithm, digest, and immutable envelope version before the first network attempt. A software upgrade must not silently recanonicalize an in-flight operation.

### Required conformance vectors

Each adapter's test suite must include paired requests and assert both canonical bytes and digest outcomes:

| ID | Pair / mutation | Required result |
| --- | --- | --- |
| D-01 | Object members supplied in different orders | Same canonical bytes and digest when the profile defines object order as irrelevant |
| D-02 | Same object with different insignificant JSON whitespace | Same canonical bytes and digest |
| D-03 | Duplicate member name in one JSON object | Reject before digesting; never silently choose first/last value |
| D-04 | Composed vs decomposed Unicode spelling | Follow the declared exact-code-point or normalization policy; sender and receiver must agree |
| D-05 | `1` vs `1.0`, large integers, exponent notation, and negative zero | Follow the selected profile's numeric semantics; reject values outside its interoperable domain |
| D-06 | Missing property vs explicit `null` | Different digest unless the versioned schema explicitly defines equivalence |
| D-07 | Array element reorder | Different digest unless the schema explicitly declares set semantics and canonical set ordering |
| D-08 | Change destination, side-effect type, API/schema version, or effect-bearing provider field | Different digest |
| D-09 | Change only a proven non-effect transport field (for example trace correlation ID) | Same digest; evidence for exclusion is documented |
| D-10 | Same envelope under a different provider namespace or canonicalization profile version | Different framed digest |
| D-11 | Boolean supplied where an integer is required | Reject at schema validation; do not coerce |
| D-12 | Retry after software upgrade with old persisted profile | Recompute/verify only with the stored profile; never silently adopt the new default |

### Acceptance rule

A digest match is meaningful only when both sides use the same persisted profile and exact namespace, and the digest covers every effect-changing field. A digest mismatch is a hard rejection. If the profile/version, original envelope, or namespace cannot be recovered for an ambiguous operation, keep it `unknown`; do not rebuild a new envelope, rotate the key, or replay.

This section defines conformance requirements, not a selected production canonicalizer. Choosing RFC 8785, a provider-native representation, or another format requires compatibility evidence from the actual sender/receiver languages and provider contract. No production serializer, dependency, schema, or delivery path is changed by this research.
