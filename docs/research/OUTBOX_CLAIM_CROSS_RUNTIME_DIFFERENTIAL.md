# Outbox claim cross-runtime differential probe

## Question

Do Python and Node.js produce identical canonical UTF-8 bytes and SHA-256 fingerprints for the constrained eight-field Outbox claim envelope when values contain a broad range of valid Unicode scalar and JSON-escaped characters?

The six frozen R263 golden vectors are useful examples, but they do not measure a larger deterministic input surface. R270 adds the safe-integer and scalar-string constraints to a unified synthetic SQLite model. This probe complements those artifacts; it does not replace the frozen vectors or claim general RFC 8785/JCS conformance.

## Method

- Generate a deterministic corpus (default 512 envelopes) from a fixed seed.
- Exercise ASCII, accented and CJK text, emoji, combining marks, U+2028/U+2029, JSON control characters, quotes, backslashes, slashes, and mixed strings.
- Include operation-version boundaries: 1, 2, 2^31-1, 2^32, 2^53-2, and 2^53-1; all generated versions remain positive safe integers.
- Canonicalize independently in Python and Node.js using the closed ASCII field set, lexicographically sorted keys, compact JSON, Unicode scalar text, no normalization, strict UTF-8, and SHA-256 over the resulting bytes.
- Compare both the exact canonical JSON text and digest for every generated envelope. The Node implementation validates field set, scalar strings, digest shape, and safe-integer range independently.

- Negative-path regression tests send malformed JSON envelopes directly to the Node CLI and require rejection of lone surrogates, unsafe versions, malformed digests, extra fields, and missing fields.

## Run

```bash
python benchmarks/probe_outbox_claim_cross_runtime_differential.py --cases 512
pytest -q tests/test_outbox_claim_cross_runtime_differential.py
```

The probe exits non-zero on the first mismatch and reports the corpus size and seed on success. Increase the case count up to 10,000 for a larger deterministic run.

## Interpretation and limits

This is differential evidence for one closed schema and one fixed corpus, not exhaustive proof over all Unicode strings or all language/runtime versions. It does not establish signature authenticity, key custody, schema evolution compatibility, storage atomicity, concurrency safety, broker ordering, provider idempotency, receiver behavior, or production Outbox readiness. It uses no production database, network, provider, credentials, replay, or external side effects.

A production protocol still needs an explicitly versioned schema, frozen independently reviewed vectors, strict validation before signing/verifying, compatibility checks for each supported runtime, and real-store/provider acceptance. T2 remains BLOCKED.


## Raw JSON parsing boundary

This probe compares canonicalization of already-materialized objects (Python dict values and the object returned by Node.js JSON.parse). It does **not** validate raw JSON object-member uniqueness. Both default parsers accept duplicate member names and retain the last value, so distinct wire payloads can collapse to the same in-memory object before this canonicalizer sees them. The generated corpus is serialized from dictionaries/objects and therefore never contains duplicate member names. A focused regression test now demonstrates Python's `json.loads` behavior and sends duplicate-member raw JSON through the actual Node CLI (`JSON.parse` followed by canonicalization), asserting that the CLI materializes the last value. It documents the boundary rather than treating last-value-wins as acceptable production policy. No claim is made about duplicate-key rejection or wire-level signature canonicalization. Any production boundary that authenticates or signs raw JSON must define and enforce a duplicate-member policy before object materialization (preferably reject duplicates); this remains a separate acceptance requirement.


## Unicode normalization is not implicit

The focused regression now compares two visually equivalent but byte-distinct workspace identifiers: NFC `café` (U+00E9) and its NFD spelling (`e` + U+0301). Both Python and Node must preserve each input sequence exactly, emit matching canonical JSON and SHA-256 within each runtime pair, and produce different bytes/digests across the two forms. This pins the protocol rule: canonicalization sorts object keys and serializes values, but does not apply NFC/NFD normalization. Callers that want normalized identifiers must normalize before the protocol boundary under a separately versioned application rule; silently normalizing inside only one runtime would change identity and signatures.


## Explicit Unicode scalar edge fixtures

The deterministic corpus now has a focused boundary regression for formatting and scalar values that are easy to miss in randomized sampling: DEL/C1 controls, soft hyphen, combining grapheme joiner, Arabic letter mark, zero-width joiner, bidi isolates, variation selector, an embedded U+FEFF, Unicode noncharacters, a private-use scalar, a regional-indicator flag, a ZWJ emoji sequence, and U+10FFFF. These are valid Unicode scalar values (the noncharacters are still scalar values); lone surrogates remain rejected. The test compares exact canonical UTF-8 JSON and SHA-256 from Python and Node for every fixture. This strengthens boundary coverage but is not exhaustive Unicode proof.


## NFC/NFD preservation across opaque identifiers

The normalization regression now applies to every non-digest text identifier in the eight-field envelope: `event_id`, `attempt_id`, `operation_id`, `workspace_id`, and `authorization_revision`. For each field, the test substitutes NFC and NFD spellings, requires distinct Python canonical bytes and SHA-256 values, and compares the exact canonical JSON and digest from the independent Node implementation. Digest fields remain constrained hexadecimal values and are not Unicode identifiers. This closes the earlier scope gap where only `workspace_id` had an explicit normalization pair. The test is still finite regression evidence, not exhaustive Unicode proof or production protocol approval.
