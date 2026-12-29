# Receipt signing bytes: restricted-domain JCS comparison

Status: research-only interoperability analysis; no production protocol change.
Decision: close — the bounded equivalence question is answered; do not broaden the serializer or change production behavior on this evidence.

## Question

Can the current v1 Python serializer be reproduced by a JCS implementation without claiming that the Python implementation is a general RFC 8785 canonicalizer?

## Finding

The initial probe was incomplete: Python `json.dumps(..., ensure_ascii=True)` escapes U+007F as `\\u007f`, while JCS requires code points outside U+0000–U+001F to be emitted as-is except quote and backslash. The receipt validator accepts U+007F because it is ASCII, so the original serializer did not match JCS over the full accepted domain. The research prototype now uses `ensure_ascii=False` with UTF-8 encoding; under the existing ASCII-only text validation and fixed ASCII property names, this removes that mismatch. This is a bounded serializer adjustment, not a general JCS implementation. The payload contains only:

- one fixed set of ASCII property names;
- ASCII string values (including lowercase hexadecimal digests);
- exact non-negative integer values bounded by 2^53 - 1;
- fixed-position arrays containing those integers and ASCII digest strings.

There are no floating-point values, booleans, nulls, nested objects, or arbitrary Unicode strings in the signed payload. Property names are fixed ASCII, so Python's Unicode code-point ordering and JCS UTF-16 code-unit ordering produce the same property order. ASCII strings have the same JCS escaping when emitted as UTF-8 with `ensure_ascii=False`: quote/backslash escapes and the mandated U+0000–U+001F control-character escapes, while U+007F is emitted literally. Python's `ensure_ascii=True` is not equivalent because it escapes U+007F. Safe non-negative integers serialize as ordinary decimal integer tokens in both models. The output is ASCII, hence its UTF-8 byte sequence is identical to its ASCII byte sequence.

This is a schema-restricted equivalence argument, not a claim that `json.dumps(sort_keys=True)` implements RFC 8785 for arbitrary JSON. It also does not remove the need for independently implemented wire-vector checks.

## Experiment

A cross-runtime probe of the representative 618-byte payload covered the maximum safe integer and several control characters, but omitted U+007F. A complete 128-code-point ASCII regression exposed the mismatch: Python with `ensure_ascii=True` emits `\\u007f`; JCS emits U+007F literally. The prototype now serializes with `ensure_ascii=False` and UTF-8 encoding. The regression's explicit escape table covers all ASCII code points, including DEL, and the existing suite covers the maximum-safe-integer acceptance boundary. The probe and tests are scoped to the constrained receipt schema; they do not prove general JCS conformance. An independent local cross-runtime check was then run with Python 3.13.5 and Node.js 22.16.0: both emitted identical 844-byte UTF-8 payloads for the full 128-code-point ASCII value and the maximum safe integer, and Node's Ed25519 verifier accepted a signature produced by Python over those exact bytes. This is a focused independent-runtime experiment, not a committed conformance harness or a general JCS certification.

The RFC 8785 rules relevant to this conclusion are: no inter-token whitespace, ECMAScript-compatible primitive serialization, control-character escaping, UTF-16 property-name ordering, and UTF-8 output. See [RFC 8785](https://www.rfc-editor.org/rfc/rfc8785.html), Sections 3.2.2–3.2.4.

## Required invariants

1. Keep every signed text field ASCII-only; do not silently broaden to arbitrary Unicode.
2. Keep every signed numeric field an exact integer in [0, 2^53 - 1]; reject booleans explicitly.
3. Keep the signed payload shape fixed: fixed keys, arrays in defined positions, no optional/null fields, no nested objects, and no floats.
4. Keep `ensure_ascii=False` and UTF-8 encoding for the signed ASCII domain; `ensure_ascii=True` reintroduces the U+007F mismatch. Freeze byte vectors for control escapes, U+007F, and boundary integers, in addition to the existing full receipt/signature vector.
5. Require each supported runtime to independently produce the published bytes and verify the published Ed25519 signature before calling the protocol interoperable.
6. If the schema later admits Unicode, floats, negative values, booleans, nulls, nested objects, or dynamic property names, this equivalence argument expires. Adopt a complete RFC 8785 implementation or define and version a new canonical wire contract.

## Non-claims

This work does not establish general JCS conformance, a production wire contract, key distribution/rotation, independent freshness roots, provider semantics, durable multi-host behavior, or exactly-once effects. The Python implementation remains the current research prototype. The frozen vector is a regression guard, not a substitute for independent cross-runtime conformance tests.
