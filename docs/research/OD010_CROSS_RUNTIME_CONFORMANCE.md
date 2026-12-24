# OD-010: independent Python and JavaScript JSON conformance runners

**Status: research-only evidence. Not a normative protocol, production parser, or adapter acceptance.**

## Scope

Two standalone runners consume one shared restricted-profile vector corpus:

- `benchmarks/probe_od010_json_conformance.py`
- `benchmarks/probe_od010_json_conformance.mjs`

Both parse raw UTF-8 bytes, canonicalize independently, and verify accepted canonical UTF-8 strings plus SHA-256 digests. Negative vectors must fail before a parsed value is returned. Accepted vectors may provide a non-canonical `raw_json` spelling; the runners must normalize it to the declared canonical bytes.

## Parser boundary

Python uses `object_pairs_hook` to reject duplicate keys before dictionary construction. JavaScript uses a small recursive-descent parser because `JSON.parse()` discards duplicate-key evidence. Both reject duplicate keys after escape decoding, so `"a"` and `"\\u0061"` are the same key.

The profile is deliberately narrow: ASCII object keys, Unicode scalar strings, non-negative safe integers, arrays preserving order, compact output, and lexicographically sorted keys. It does not claim RFC 8785/JCS compatibility.

## Coverage

The shared corpus now includes:

- 9 accepted cases: canonical and alternate whitespace/key-order spellings, escaped-vs-literal Unicode, slash escaping, nested arrays, object ordering, and JSON control escapes.
- 18 rejected cases: duplicate keys (including escaped-equivalent keys and nested duplicates), numeric-domain/token violations, malformed JSON structure/escapes, non-ASCII keys, lone surrogates, BOM, and malformed UTF-8 bytes.
- Every accepted case fixes the exact canonical UTF-8 bytes and SHA-256 digest.

Run:

```sh
python benchmarks/probe_od010_json_conformance.py
node benchmarks/probe_od010_json_conformance.mjs
```

The probes are standalone and are not automatically run by repository CI unless a future, separately reviewed change wires them into a test target.

## Evidence boundary and next gates

- These are deterministic control fixtures, not a complete grammar/schema suite or property-based fuzzing.
- The runners do not validate the OD-010 envelope schema, authenticated principal/workspace binding, authorization, replay semantics, or dispatch.
- No PICKLANG or PROLEPSIS/WEAVE implementation is exercised; those runtimes need independent implementations and review.
- No production code, API, schema, dependencies, CI workflow, ACL, runtime dispatch, or external side effect is changed.
- Hashes detect accidental mismatch only; they do not authenticate producers.
- Remaining gates: bounded-depth/size behavior, property-based generation, malformed UTF-8/escape fuzzing, schema validation, and cross-runtime execution in every intended runtime.

## Current conclusion

The corpus now tests normalization of alternate legal JSON spellings as well as rejection boundaries. This improves parser/canonicalizer fixture coverage but does not close OD-010 or establish production interoperability.
