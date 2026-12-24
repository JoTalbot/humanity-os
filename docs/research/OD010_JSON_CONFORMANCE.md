# OD-010 follow-up: JSON wire-format conformance vectors

**Status: research-only proposal. These vectors are not yet a normative protocol or a production acceptance test.**

## Why this follow-up exists

The OD-010 prototype hashes a Python object after parsing it. Its current serializer uses sorted keys, compact separators, UTF-8 output, and rejects non-finite numbers. That is deterministic inside the checked-in Python implementation, but it does not by itself establish cross-language wire compatibility.

A specific parser ambiguity remains: the CLI currently calls Python `json.loads()` with its default object-pairs behavior. Duplicate object keys are silently collapsed (last value wins). Other runtimes may keep the first value or reject the input. A digest calculated after parsing cannot recover the discarded duplicate-key evidence.

## Proposed restricted profile

The accompanying `benchmarks/od010_json_conformance_vectors.json` proposes a narrow profile for the current envelope schema:

- UTF-8 bytes only.
- Fixed ASCII schema keys, sorted lexicographically.
- Unicode scalar-value strings; no lone surrogate code points; no normalization.
- Integer values only, in the interoperable range 0 through 2^53-1.
- No insignificant whitespace; minimal JSON escaping.
- Array order is preserved.
- Duplicate object keys are rejected by the wire parser before object construction.

This is deliberately **not** a claim of RFC 8785/JCS compliance. The current envelope is a small fixed schema; adopting a restricted profile is easier to reason about than claiming general JSON canonicalization.

## Control vectors

Five accepted vectors provide expected canonical UTF-8 strings and SHA-256 values: ASCII key ordering, literal non-ASCII Unicode, escaped control characters, the safe-integer upper boundary, and an empty object.

Five negative vectors require rejection: duplicate keys, fractional numbers, integers above 2^53-1, NaN, and an unpaired surrogate.

The expected hashes were calculated from the exact canonical UTF-8 strings included in the JSON file. A future conformance runner must independently reproduce both bytes and digests in Python, JavaScript/TypeScript, and any selected PICKLANG/WEAVE implementation.

## Immediate source-audit finding

The OD-010 prototype's `json.loads()` call does not currently reject duplicate object keys. This is a research-prototype parser gap, not a production HUMANITY OS vulnerability: the prototype is not connected to runtime, authorization, persistence, or dispatch. Before any adapter is accepted, add a duplicate-rejecting `object_pairs_hook` (or equivalent strict parser) and tests that submit raw JSON bytes, not only already-constructed dictionaries.

## Acceptance gates

1. Every accepted vector produces byte-for-byte identical UTF-8 output in each implementation.
2. Every accepted vector produces the listed SHA-256 digest.
3. Every rejected vector fails before envelope projection.
4. Duplicate keys are detected from raw input before a dictionary/map can erase them.
5. Parsers reject non-finite numbers, fractional numeric fields, unsafe integers, and lone surrogates consistently.
6. Fuzz/property tests cover nested object order, array order, control characters, Unicode edge cases, and malformed UTF-8.
7. CI executes the checked-in conformance runner; a green repository-wide CI run alone is not evidence that these vectors ran.

## Safety boundary

This work does not add an adapter, external runtime, network endpoint, executable payload, capability grant, identity binding, or dispatch path. Envelope identity fields remain untrusted claims. HUMANITY OS must derive the authenticated principal and workspace independently and re-authorize any future action using its own catalog and ACL state.

OD-010 remains **Open**. The vectors are a research artifact and require independent implementation/review before they can become normative.
