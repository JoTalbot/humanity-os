# Outbox claim-envelope canonicalization conformance

Status: research-only conformance vectors for the synthetic R258 claim envelope. This does not define a production wire protocol or establish provider acceptance.

## Purpose

R258 binds an accepted event ID and attempt ID to a SHA-256 fingerprint of eight immutable fields. The state-machine probe used deterministic Python JSON serialization, but a fingerprint is only useful across process and language boundaries if every implementation emits exactly the same bytes.

This artifact freezes six golden vectors and verifies them independently in Python and JavaScript. The cases cover ASCII, multibyte UTF-8, a decomposed combining sequence, JSON control-character escaping, and an astral-plane character.

## v1 byte profile

For this fixed schema only:

1. The object has exactly these fields: `authorization_revision`, `attempt_id`, `claim_token_digest`, `event_id`, `operation_id`, `operation_version`, `payload_sha256`, and `workspace_id`.
2. Property names are sorted in ascending ASCII order.
3. JSON uses no insignificant whitespace: separators are `:` and `,`.
4. String values are emitted as Unicode scalar text without ASCII escaping; JSON-required control characters use the JSON escapes emitted by `JSON.stringify`.
5. The result is encoded as strict UTF-8, then SHA-256 is computed over those exact bytes.
6. No Unicode normalization is applied. NFC and NFD spellings are different byte sequences and therefore different identities.
7. `operation_version` is a positive safe integer in `[1, 2^53 - 1]`, not a boolean or floating-point value. This bound is required because JavaScript `Number` cannot represent every larger integer exactly. The two digest fields are lowercase 64-character SHA-256 hex strings. Identifiers and revisions are non-empty strings.

This profile is deliberately constrained and is not a claim of full RFC 8785/JCS compatibility. RFC 8785 specifies ECMAScript primitive serialization, UTF-16 code-unit property sorting, UTF-8 output, and preservation of Unicode strings without normalization; see [RFC 8785 §3.2](https://www.rfc-editor.org/rfc/rfc8785.html). This envelope uses a closed set of ASCII property names, scalar strings, and one safe integer, so its fixed-key order is identical in Python and JavaScript. The existing R258 Python model currently checks only that `operation_version` is a positive exact integer; it does not yet enforce the upper safe-integer bound. R259's SQLite prototype needs the same bound. Treat that as an upstream validation gap, not as something these vectors silently fix. A production protocol must version the schema and enforce all constraints before another language signs or verifies these bytes.

## Golden vectors

The machine-readable source of truth is `benchmarks/outbox_claim_canonical_vectors.json`. Each case stores its exact canonical JSON text and SHA-256 digest. Do not regenerate expected values from the implementation under test; that would turn the test into a tautology.

| Vector | Edge covered |
|---|---|
| `ascii` | Baseline field order, compact separators, digest |
| `multibyte` | UTF-8 encoding of accented, CJK, and emoji text |
| `composed-accent` / `combining-sequence` | Same text in NFC/NFD forms; explicit no-normalization behavior |
| `control-escapes` | Newline, tab, quote, and backslash escaping |
| `astral-plane` | Non-BMP scalar encoding |

## Verification

Run the Python focused tests:

```bash
pytest -q tests/test_outbox_claim_canonical_vectors.py
```

Run the independent JavaScript verifier:

```bash
node scripts/check_outbox_claim_canonical_vectors.mjs
```

Both implementations must match the frozen canonical JSON text and digest for all six vectors. The Python test also checks the existing R258 `ClaimEnvelope` implementation directly.

## Limits and production follow-up

- These vectors prove agreement for the six frozen examples only; they are not exhaustive language-runtime conformance.
- They do not prove signature authenticity, key custody, transaction isolation, uniqueness under concurrency, durable storage, broker ordering, provider idempotency, or receiver behavior.
- The separate R262 follow-up in PR #2629 adds fail-closed UTF-8 scalar validation to the R258 probe; this R263 vector set uses valid scalar text and does not duplicate that guard. Agent 4 should reconcile both research branches together. The R259 concurrent SQLite prototype separately needs the same 64-character digest and Unicode-scalar constraints before serialization/transaction lookup.
- Production adoption needs a versioned schema, strict scalar validation, cross-language vectors owned by the protocol, explicit normalization policy, and compatibility tests across supported runtime versions.

No production Outbox/store/schema/API/worker/provider/delivery/workflow/runtime/credentials/deployment/release changes are included. T2 production Outbox acceptance remains BLOCKED.
