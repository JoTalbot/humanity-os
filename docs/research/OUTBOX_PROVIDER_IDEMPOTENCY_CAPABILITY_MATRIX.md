# Outbox provider idempotency capability matrix

Status: research-only, documentation-backed comparison. No provider account, sandbox, live endpoint, or adapter was exercised. A documented feature is not proof that a particular endpoint, merchant account, region, API version, or credential configuration satisfies the Humanity OS receiver contract.

Research snapshot: 2026-12-25. Parent protocol contract: `docs/research/OUTBOX_RECEIVER_IDEMPOTENCY_AND_AMBIGUOUS_DELIVERY.md`.

## Executive finding

Provider idempotency is not a portable boolean. The safe retry window, key scope, concurrency behavior, and replay semantics differ by provider and sometimes by API version or endpoint.

The adapter must therefore declare capabilities per **provider + API version + endpoint + account/merchant + region + side-effect type**. Missing or ambiguous fields default to `unknown`, not `supported`.

The strongest operational constraint is retention: automatic retries must stop before the shortest documented deduplication horizon can expire. A key reused after expiry may be treated as a new operation. The original key and immutable local `operation_version` must remain available for manual reconciliation; expiry must never silently mint a replacement key.

## Documentation-backed comparison

| Provider surface | Key / scope | Documented retention | Duplicate and concurrency behavior | Important failure semantics | Research classification |
| --- | --- | --- | --- | --- | --- |
| Stripe API v1 mutating requests | `Idempotency-Key`; up to 255 chars. Incoming parameters are compared with the original. | Keys may be pruned after they are at least 24 hours old. Treat 24 hours as the maximum conservative automatic-retry horizon, minus a safety margin. | Once endpoint execution begins, the first status/body is saved and replayed for the same key, including 500 responses. Validation failures and concurrent conflicts before endpoint execution are not saved. | Retrying a cached 500 with the same key returns that saved 500; a new key risks a second operation. Validation and concurrent-conflict cases may be retried according to the API's documented guidance. | Conditional support; endpoint and account verification still required. |
| Stripe API v2 | Same broad idempotency concept, but behavior differs from v1. | Do not inherit v1 retention or response semantics without the exact v2 endpoint contract. | Stripe documents retries that do not repeat successful operations and may complete failed/partially failed work, returning an updated response. | v1 cached-response assumptions are not portable to v2. | Unknown until the exact v2 operation is reviewed. |
| PayPal REST APIs using `PayPal-Request-Id` | Caller-generated ID; API reference must confirm support for the specific operation. | Generic request guide says up to 45 days; endpoint-specific retention may be shorter or otherwise different. | Same ID is recognized as a duplicate and the original result is returned while the server retains the ID. | The generic guide describes retention of up to 45 days, but this is not a minimum guarantee for every endpoint. PayPal's Commerce Cart `/complete` documentation, for example, specifies a 72-hour key-retention period and says a retry with the same key returns the original response even if the body differs; its Create Cart guidance demonstrates same-key replay but does not establish the same retention period. The 2026 PayPal guidance also notes endpoint-specific variation (reported examples range from 6 hours to 45 days). The API reference for the exact operation is authoritative: do not infer a 45-day horizon from the generic guide, and never reuse the key for a different logical request. | Conditional support; never use 45 days as a universal endpoint guarantee. |
| Adyen POST APIs using `idempotency-key` | Maximum 64 characters; keys are stored at company-account level. Duplicate checks do not cross regional endpoints. | 7–14 days after first submission. Use 7 days as the conservative lower bound, then subtract a safety margin. | Same key can return the first response. A concurrent duplicate may return 409/422 with error 704 while the first request is in progress. | Retry only when the response includes `transient-error: true`; absent/false means do not retry. Error 703/503 indicates the idempotency data store is unavailable and is marked transient. | Conditional support; region and account scope are mandatory parts of key identity. |

Sources are linked in the references section. This table reports published provider behavior, not a successful Humanity OS integration test.

## Consequences for the adapter contract

### 1. Retry deadline is a capability, not a global constant

For a provider/endpoint capability record, define:

- `first_submission_at`: durable local timestamp recorded before the first network attempt.
- `retention_lower_bound`: the shortest guaranteed deduplication retention documented for the exact endpoint and scope.
- `safety_margin`: an explicit allowance for clock skew, delayed requests, provider propagation, and operational scheduling.
- `automatic_retry_deadline = first_submission_at + retention_lower_bound - safety_margin`.

If the endpoint publishes only an upper bound (for example, “up to 45 days”) and no guaranteed lower bound, the value is **not** sufficient to calculate a safe retry deadline. Mark the retention lower bound unknown and do not enable automatic retry of ambiguous outcomes.

A retry deadline governs new automatic sends. It does not authorize deleting the original operation identity or treating an expired unknown operation as failed.

### 2. Key identity must bind to the complete provider scope

The persisted idempotency identity should bind to:

`(provider, api_version, endpoint, account_or_merchant, region, side_effect_type, operation_id, operation_version)`

The exact provider key can be a deterministic opaque derivation or a random value allocated once and durably stored. Do not expose workspace IDs, customer data, access tokens, or raw payloads in the key. Keep a separate canonical request digest.

A region change is not a retry when the provider's deduplication store is region-local. For Adyen, sending the same key to another regional endpoint is explicitly outside the documented duplicate-check scope. Treat that as a new delivery domain and require an owner-authorized new operation or provider-side reconciliation; do not fail over an ambiguous side effect to another region automatically.

### 3. HTTP status alone is not a retry policy

- Stripe API v1 can cache a 500 after endpoint execution starts. Repeating the same key can repeat the cached 500, not make progress. Do not rotate the key to “get past” it.
- Stripe validation failures and pre-execution concurrent conflicts are not saved as idempotent results; only endpoint-specific guidance can classify these as retryable.
- Adyen's `transient-error: true` is a positive retry signal for the same key. A 409/422 in-progress response without that signal is not a generic permission to retry immediately.
- PayPal's generic header guide describes timeout/500 retries within the retained-ID window, but the exact operation reference remains authoritative for whether the header is supported and what it returns.

Every adapter must classify outcomes into at least `definitive_pre_effect_failure`, `accepted_or_completed`, `provider_retryable_same_key`, and `ambiguous_unknown`. Unrecognized responses default to `ambiguous_unknown`.

### 4. Webhooks and status lookup are reconciliation evidence, not duplicate prevention

Provider webhooks can help discover a completed remote effect after a lost HTTP response. They need their own signature validation, event deduplication, account/region binding, and correlation to the persisted operation/key. A webhook that merely resembles the request is not sufficient proof.

A status lookup is authoritative only when its consistency and scope guarantee that “not found” rules out an already accepted or delayed in-flight request. Eventual consistency, delayed webhooks, or a lookup that searches a different merchant/region cannot justify retry.

### 5. Capability states

Use explicit states in the adapter registry:

- `unknown`: default; no automatic retry after an ambiguous outcome.
- `documented`: official documentation exists, but the exact configured endpoint/scope has not been verified.
- `verified_sandbox`: controlled sandbox contract tests passed for the exact endpoint and API version; still not a claim about live account configuration.
- `enabled`: owner-approved production configuration with recorded evidence, retention deadline, region, API version, monitoring, and a tested kill switch.
- `unsupported`: required key, retention, or duplicate semantics are absent or contradicted.

Never infer `enabled` from `documented` or `verified_sandbox`.

## Suggested capability manifest

The registry should capture at least:

| Field | Requirement |
| --- | --- |
| provider / api_version / endpoint | Exact immutable API surface |
| account_or_merchant / region | Explicit deduplication scope |
| side_effect_type | Charge, refund, message send, resource create, etc. |
| key_header / max_length / charset | Exact transport constraints |
| retention_lower_bound / safety_margin | Required to compute retry deadline |
| same_key_same_request | Original result or documented equivalent |
| same_key_different_request | Must reject or otherwise safely disambiguate |
| concurrent_duplicate | Exact in-progress response and retry signal |
| response_replay | Status/body semantics, including cached errors |
| status_lookup | Authority, consistency, scope, and propagation delay |
| webhook_correlation | Signature, dedupe, account/region, operation mapping |
| evidence_refs / verified_at | Official docs, API version, test evidence, date |
| capability_state / owner_approval | Explicit gate; unknown by default |

## Acceptance matrix before enabling an adapter

1. Verify the exact endpoint accepts the idempotency header and document its scope.
2. Submit a deterministic sandbox operation twice with the same key and same request; assert one durable receiver effect and equivalent result semantics.
3. Submit the same key concurrently; retain both caller outcomes and assert the documented in-progress behavior.
4. Submit the same key with a changed canonical request; assert rejection or a documented safe conflict.
5. Simulate receiver commit followed by dropped response; restart the worker and retry with the exact persisted key before the conservative deadline; assert one remote effect.
6. Exercise the provider's documented retryable and non-retryable error signals, including cached 500 or transient-error headers where applicable.
7. Test the deadline boundary and verify the dispatcher stops automatic retries before retention can expire.
8. Verify account and region isolation; prove that failover does not silently cross a deduplication boundary.
9. Verify webhook/status reconciliation for delayed and duplicate evidence.
10. Verify that an expired `unknown` operation remains `unknown` and requires manual/provider-specific resolution rather than key rotation.

These are proposed acceptance scenarios, not tests executed in this batch. A sandbox pass is necessary evidence but does not itself authorize live delivery.

## Research decision

The receiver contract in R76 remains provider-neutral. This matrix adds the missing operational rule: **retry safety is bounded by the provider's minimum guaranteed retention and exact deduplication scope**. Provider adapters must be endpoint-specific and capability-gated. For ambiguous outcomes, reuse the immutable key while inside the verified horizon; outside it, stop automatic delivery and reconcile without creating a new key.

No provider credentials were used. No sandbox or live calls, repository tests, load tests, benchmarks, worker runs, or real deliveries were performed. No production code, schema, test, workflow, runtime, deployment, release, Issue, or `main` branch was changed.

## References

- Stripe, [Idempotent requests](https://docs.stripe.com/api/idempotent_requests) (API v1/v2 behavior, key length, retention, parameter comparison, pre-execution conflict handling).
- PayPal, [Making PayPal REST API requests](https://developer.paypal.com/api/make-api-requests/) (PayPal-Request-Id and the requirement to verify support in the specific API reference).
- PayPal, [Commerce Cart idempotent requests](https://developer.paypal.com/api/rest/integration/commerce-cart-api/integrate) (`/complete` retains its key for 72 hours; same-key retry returns the original response even if the body differs).
- PayPal, [Handling PayPal Payment Errors](https://developer.paypal.com/community/blog/Handling_PayPal_Payment_Errors/) (endpoint examples with different idempotency retention periods; use the specific endpoint contract).
- Adyen, [API idempotency](https://docs.adyen.com/development-resources/api-idempotency) (key length, company-account scope, 7–14 day retention, regional boundary, transient-error handling).
- AWS Builders' Library, [Making retries safe with idempotent APIs](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/) (atomic coupling of token and side effect; late-arriving requests and retention).
