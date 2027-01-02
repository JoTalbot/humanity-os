# Outbox endpoint capability manifest: fail-closed prototype

Status: research prototype, not a production registry or dispatch policy. The validator is standalone, uses only the Python standard library, and performs no network I/O.

## Why a manifest is needed

The receiver contract (R76) requires a stable persisted operation identity and honest `unknown` handling. The provider comparison (R84) shows that retention, key scope, duplicate concurrency, and replay behavior vary by provider surface. A single `supports_idempotency=true` flag cannot express these constraints safely.

The manifest therefore binds evidence to an exact endpoint configuration:

`provider + api_version + endpoint + account_or_merchant + region + side_effect_type`

Changing any member creates a distinct capability record. In particular, region changes must not be treated as transparent failover when the provider's deduplication store is region-local.

## Manifest fields

Each JSON record contains:

| Field | Meaning |
| --- | --- |
| `provider`, `api_version`, `endpoint` | Exact provider API surface |
| `account_or_merchant`, `region` | Deduplication namespace |
| `side_effect_type` | Semantic effect being protected |
| `key_header`, `max_key_length`, `key_charset` | Transport constraints |
| `retention_lower_bound_seconds` | Minimum guaranteed retention; null if unknown |
| `safety_margin_seconds` | Explicit allowance deducted from retention |
| `same_key_same_request` | Whether duplicate request returns/converges on original effect |
| `same_key_different_request` | Whether changed semantic request is rejected |
| `concurrent_duplicate` | Whether concurrent duplicates converge safely |
| `response_replay` | Whether the original outcome can be recovered |
| `status_lookup`, `webhook_correlation` | Reconciliation capability declarations |
| `evidence_refs`, `verified_at` | Official contract and dated verification evidence |
| `capability_state` | `unknown`, `documented`, `verified_sandbox`, `enabled`, or `unsupported` |
| `owner_approval` | Explicit production enablement gate |

Core semantic values are `verified`, `documented`, `unknown`, or `unsupported`. Unknown or missing evidence never becomes a positive capability by inference.

## Retry-deadline rule

For the persisted first-submission timestamp (t_0), guaranteed retention lower bound (R), explicit safety margin (M), and maximum positive local-clock error (S):

`deadline = t0 + R - M - S`

The deadline is computable only when (R) is a documented lower bound, (M >= 0), (S >= 0), (M + S < R), and the capability state is `verified_sandbox` or `enabled`. The timestamp must be timezone-aware. Because a local submission clock may be ahead of UTC by up to S, subtract S as well as M; subtracting only retry-time skew is insufficient. An upper bound such as “up to 45 days” is not a lower bound and must be represented as null. `documented` is not sufficient to turn on automatic retry.

An operation whose outcome is ambiguous retains its original key and immutable `operation_version`. After the deadline, stop automatic sends and reconcile; do not rotate the key. A valid manifest is not itself authorization to send. The production state additionally requires owner approval, exact evidence, and independent operational controls.

## Prototype

Run:

`python benchmarks/validate_outbox_capability_manifest.py path/to/manifest.json --first-submission-at 2026-12-25T12:00:00Z`

The tool validates the shape and state gates, then prints either a conservative retry deadline or `DISABLED`. Each record must provide `max_submission_clock_skew_seconds`, a conservative upper bound on how far the persisted first-submission timestamp can be ahead of true UTC. If that bound is unknown, do not enable automatic retry. The CLI accepts only timezone-aware ISO-8601 timestamps; the library function also fails closed for naive timestamps. It does not make provider calls, validate that evidence URLs are truthful, or prove that the account/endpoint configuration matches the manifest.

## Safety limits and next acceptance gates

- Keep the registry research-only until a production owner defines who may approve and revoke an adapter.
- Add schema versioning, immutable evidence history, expiry/revalidation policy, and signed approval records before production use.
- Persist the first-submission timestamp and the clock-skew bound used to derive the deadline in the same durable operation record; do not recompute from a later wall clock.
- Verify endpoint semantics in sandbox with the acceptance scenarios in the provider matrix; test concurrent duplicates and commit-then-drop-response behavior.
- Validate that provider account, region, endpoint, and API version are bound to the runtime credential/configuration, not merely copied from a JSON file.
- Add durable storage and atomic coupling between capability snapshot, operation identity, and dispatch authorization.
- Test revocation during an in-flight operation and ensure it blocks new sends without rewriting prior outcomes.
- Keep `unknown` and expired-retention operations non-retriable without explicit provider-specific reconciliation.

No production code, schema, tests, workers, workflows, credentials, runtime, delivery, deployment, release, or `main` branch was changed by this prototype. No provider sandbox/live calls or repository test suite were executed.


## Clock uncertainty regression

The retry horizon must account for positive skew in the persisted first-submission timestamp, not only skew observed when a retry is considered. If that timestamp may be S seconds ahead of true UTC, using t0 + R - M can overrun the provider's guaranteed retention by S. The conservative bound is t0 + R - M - S. The prototype therefore requires a non-negative integer max_submission_clock_skew_seconds, rejects a budget where M + S >= R, normalizes aware timestamps to UTC, and returns DISABLED for naive timestamps. The bound must be persisted with the operation and must not be silently reduced on retry.
