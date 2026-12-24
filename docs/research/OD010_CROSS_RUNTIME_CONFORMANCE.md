# OD-010: independent Python and JavaScript JSON conformance runners

**Status: research-only evidence. Not a normative protocol, production parser, or adapter acceptance.**

## Scope

This follow-up turns the the shared restricted-profile vectors into executable, independent raw-byte runners:

- `benchmarks/probe_od010_json_conformance.py`
- `benchmarks/probe_od010_json_conformance.mjs`

Both runners load the same checked-in vector file, parse raw UTF-8 bytes, canonicalize independently, and verify accepted canonical UTF-8 strings plus SHA-256 digests. They also require all negative vectors to fail before a parsed value is returned.

## Important implementation detail

Python uses `object_pairs_hook` to reject duplicate keys before dictionary construction. JavaScript does not rely on `JSON.parse()` for objects: its small recursive-descent parser tracks each object's keys while reading raw input, because `JSON.parse()` has already discarded duplicate-key evidence by the time it returns.

The profile is deliberately narrow: ASCII object keys, Unicode scalar strings, non-negative safe integers, arrays preserving order, compact output, and lexicographically sorted keys. Neither implementation claims RFC 8785/JCS compatibility.

## Run

```sh
python benchmarks/probe_od010_json_conformance.py
node benchmarks/probe_od010_json_conformance.mjs
```

Each runner should report 5 accepted and 15 rejected vectors. They are standalone probes and are not automatically run by repository CI unless a future, separately reviewed change wires them into a test target.

## Evidence boundary

- Shared vectors are control fixtures, not a complete grammar or schema conformance suite. The negative set includes duplicate keys, numeric-domain/token violations, malformed JSON structure and string escapes, non-ASCII keys, a lone surrogate, a UTF-8 BOM, negative zero, nested duplicate keys, and malformed UTF-8 bytes (represented as hex so the fixture itself remains valid UTF-8).
- The runners do not validate the OD-010 envelope schema, authenticated principal/workspace binding, authorization, replay semantics, or dispatch.
- No PICKLANG or PROLEPSIS/WEAVE implementation is exercised; those runtimes require their own independent implementation and review.
- No production code, API, schema, dependencies, CI workflow, ACL, runtime dispatch, or external side effect is changed.
- Hashes detect accidental byte mismatch; they do not authenticate producers or protect against maliciously chosen payloads.
- Fuzz/property tests and broader nested/array-order coverage remain follow-up gates.

## Current conclusion

The shared vectors now have two independent executable implementations, including duplicate-key rejection at every object depth and strict raw UTF-8 decoding. This narrows several parser-boundary uncertainties but does not close OD-010. Treat the result as prototype-level conformance evidence only.
