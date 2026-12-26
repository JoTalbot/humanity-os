# Unified Outbox claim envelope: schema compatibility and atomic binding

Status: synthetic research prototype only. This is not a production adapter or a production protocol ratification.

## Finding

R258 defines an eight-field immutable claim identity:
- event ID and attempt ID;
- operation ID and operation version;
- workspace ID and payload digest;
- authorization revision and claim-token digest.

R259's SQLite concurrency prototype persists only five fields: event ID, attempt ID, operation ID, workspace ID, and payload digest. Its unique constraints and `BEGIN IMMEDIATE` model useful transaction behavior, but its stored fingerprint cannot distinguish changes to operation version, authorization revision, or claim-token binding because those fields are absent. R263 separately defines a constrained cross-runtime canonical byte profile, while R262 adds UTF-8 scalar and safe-integer validation to the R258 model.

The artifacts therefore cover complementary pieces, not one compatible end-to-end envelope. A successful R259 concurrency result must not be interpreted as proving the complete R258 identity contract.

## Unified prototype

This batch adds a separate SQLite model that persists all eight R258 fields, their canonical UTF-8 envelope bytes, and the SHA-256 fingerprint in the same transaction as the attempt binding. It uses:
- exact scalar validation before fingerprinting or database access;
- lowercase 64-character SHA-256 validation for both digests;
- `operation_version` restricted to exact positive integers in `[1, 2^53 - 1]`;
- `BEGIN IMMEDIATE`, unique event and attempt identities, and a durable canonical-envelope row;
- exact redelivery as an idempotent no-op, event-ID reuse with any changed immutable field as equivocation, and attempt rebinding as rejection.

The tests mutate each immutable field independently and check that invalid values do not create ledger rows. The concurrency probe checks that only one concurrent exact delivery is accepted.

## Cross-runtime profile

Canonical bytes use compact JSON, sorted fixed ASCII property names, UTF-8 encoding, no Unicode normalization, and JSON integer notation. This is the constrained R263 profile for this closed schema, not a claim of general RFC 8785/JCS compliance. The safe-integer bound is required so Python arbitrary-precision integers cannot disagree with JavaScript Number semantics.

## Validation and limits

Run:
```bash
pytest -q tests/test_unified_outbox_claim_envelope.py
python benchmarks/probe_unified_outbox_claim_envelope.py --database /tmp/unified-claims.sqlite
```

No local test execution is claimed in this connector-only batch. Exact-final-head GitHub Actions is required. The SQLite model does not prove broker acknowledgement ordering, process/power-loss durability, filesystem behavior, another database engine's isolation semantics, provider idempotency, token secrecy, signature authenticity, or production migrations. A production design still needs an authenticated authorization/claim-token boundary, durable-store fault injection, and provider-specific evidence.

No production Outbox/store/schema/API/worker/provider/delivery/workflow/runtime/credentials/main/deployment/release changes are made. T2 production Outbox acceptance remains BLOCKED. Agent 5 does not merge.
