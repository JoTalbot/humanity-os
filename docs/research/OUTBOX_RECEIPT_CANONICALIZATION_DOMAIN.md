# Receipt signing bytes: restricted-domain JCS comparison

Status: research-only interoperability analysis; no production protocol change.
Decision: close — the bounded equivalence question is answered; do not broaden the serializer or change production behavior on this evidence.

## Question

Can the current v1 Python serializer be reproduced by a JCS implementation without claiming that the Python implementation is a general RFC 8785 canonicalizer?

## Finding

For the current receipt schema, the answer is yes, provided the schema constraints remain enforced. The payload contains only:

- one fixed set of ASCII property names;
- ASCII string values (including lowercase hexadecimal digests);
- exact non-negative integer values bounded by 2^53 - 1;
- fixed-position arrays containing those integers and ASCII digest strings.

There are no floating-point values, booleans, nulls, nested objects, or arbitrary Unicode strings in the signed payload. Property names are fixed ASCII, so Python's Unicode code-point ordering and JCS UTF-16 code-unit ordering produce the same property order. ASCII strings have the same JSON escaping under the relevant serializers: quote/backslash escapes and the mandated control-character escapes. Safe non-negative integers serialize as ordinary decimal integer tokens in both models. The output is ASCII, hence its UTF-8 byte sequence is identical to its ASCII byte sequence.

This is a schema-restricted equivalence argument, not a claim that `json.dumps(sort_keys=True)` implements RFC 8785 for arbitrary JSON. It also does not remove the need for independently implemented wire-vector checks.

## Experiment

A cross-runtime probe used a representative payload with the maximum safe integer (9,007,199,254,740,991) in the sequence and tuple counters, plus an ASCII identifier containing quote, backslash, newline, tab, U+0000, and U+0001. Python's current `json.dumps(..., sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)` output was compared with ECMAScript `JSON.stringify` over the same object. Both produced the same 618-byte representation. A focused Python regression freezes the control-character/quote/backslash escape sequence, and a second regression exercises all 128 ASCII code points against an explicit JSON escape table. The existing suite covers the maximum-safe-integer acceptance boundary. This expands the ASCII-domain regression, but is still not an exhaustive proof of an independent JCS implementation.

The RFC 8785 rules relevant to this conclusion are: no inter-token whitespace, ECMAScript-compatible primitive serialization, control-character escaping, UTF-16 property-name ordering, and UTF-8 output. See [RFC 8785](https://www.rfc-editor.org/rfc/rfc8785.html), Sections 3.2.2–3.2.4.

## Required invariants

1. Keep every signed text field ASCII-only; do not silently broaden to arbitrary Unicode.
2. Keep every signed numeric field an exact integer in [0, 2^53 - 1]; reject booleans explicitly.
3. Keep the signed payload shape fixed: fixed keys, arrays in defined positions, no optional/null fields, no nested objects, and no floats.
4. Freeze byte vectors for control escapes and boundary integers, in addition to the existing full receipt/signature vector.
5. Require each supported runtime to independently produce the published bytes and verify the published Ed25519 signature before calling the protocol interoperable.
6. If the schema later admits Unicode, floats, negative values, booleans, nulls, nested objects, or dynamic property names, this equivalence argument expires. Adopt a complete RFC 8785 implementation or define and version a new canonical wire contract.

## Non-claims

This work does not establish general JCS conformance, a production wire contract, key distribution/rotation, independent freshness roots, provider semantics, durable multi-host behavior, or exactly-once effects. The Python implementation remains the current research prototype. The frozen vector is a regression guard, not a substitute for independent cross-runtime conformance tests.
