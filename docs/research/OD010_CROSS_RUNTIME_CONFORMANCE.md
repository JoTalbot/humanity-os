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
- Hashes detect accidental byte mismatch; they do not authenticate producers or protect against maliciously chosen payloads.
- The deterministic 1,000-case differential corpus is now documented below; broader property-based generation, grammar coverage, schema/auth/replay semantics, and independent security review remain follow-up gates.

## Current conclusion

The shared vectors now have two independent executable implementations, including duplicate-key rejection at every object depth and strict raw UTF-8 decoding. This narrows several parser-boundary uncertainties but does not close OD-010. Treat the result as prototype-level conformance evidence only.


## Deterministic differential corpus — 2026-12-24

A new standalone probe, `benchmarks/probe_od010_deterministic_fuzz.py`, generates a fixed-seed corpus and runs the two checked-in raw-byte runners in isolated temporary directories:

- 500 accepted nested values: ASCII-key objects, arrays, null/boolean values, non-negative safe integers, Unicode scalar strings, control characters, and escaped quotes/backslashes.
- 300 rejected grammar/profile mutations: negative and fractional numbers, exponent notation, unsafe integers, non-ASCII keys, trailing values, malformed escapes, lone surrogates, invalid constants, leading zeros, and malformed structures. Every third mutation is wrapped as a nested object value, preserving a valid outer JSON structure where the inner mutation itself is valid JSON.
- 100 malformed UTF-8 byte sequences, represented as hex.
- 100 duplicate-key cases, split between root and nested objects.

The corpus is deterministic (`seed=20261224`) and reports a separate summary for each runtime. In the connector-only execution environment, local copies reconstructed from the fetched current-main Python/JavaScript runner sources both passed 500 accepted and 500 rejected cases (Python 3.13.5; Node 22.16.0). The original 5 accepted / 15 rejected vector set also passed in both local copies, including accepted canonical UTF-8/SHA-256 checks.

**Evidence limitation:** the checked-in fuzz script was not executed from a full repository checkout in this batch; the local run used reconstructed copies of the current-main runner source. The checked-in script is intended to run the actual repository runner files in a full checkout. Exact-head CI for the new probe remains pending. The deterministic 1,000-case corpus is finite, not grammar-complete fuzzing, a property-based proof, a security audit, or production protocol acceptance.

OD-010 remains open. No production runtime, envelope schema, authenticated principal/workspace binding, authorization, replay handling, dispatch, PICKLANG/WEAVE implementation, dependencies, CI workflow, or external action is changed or accepted by this research.


### Nested mutation coverage correction

The deterministic generator wraps every third negative base document as `{"outer": <document>}`. This exercises profile violations beneath a valid parent object (for example, a nested non-ASCII key or negative integer) instead of accidentally manufacturing a malformed outer object by textual key replacement. Mutations that are themselves malformed JSON remain malformed after wrapping and continue to exercise parser rejection.
## Resource-bound audit — 2026-12-24

A source review of the Python and JavaScript raw-byte runners found that neither parser currently defines an explicit maximum wire-byte size or nesting depth. The deterministic corpus is intentionally shallow (generated values stop at depth 3), so its 1,000 cases do not exercise resource-exhaustion boundaries.

A local Python micro-probe using the checked-in Python runner's current parse/validation shape (`json.loads` followed by the same recursive value validation) accepted nested-array depths through 2,048 in this environment; depth 4,096 and 8,192 raised `RecursionError`. This is a runtime implementation limit, not a deliberate protocol bound. No Node stack threshold was measured, and no full-checkout runner execution is claimed.

Recommended pre-adoption contract:
- Reject raw payloads larger than 256 KiB before UTF-8 decoding or string allocation.
- Define a shared maximum nesting depth of 64, with an explicit rule for whether the root container counts as depth 1.
- Enforce depth while scanning/parsing, not by recursively walking an already materialized object.
- Test exact byte/depth boundaries (limit and limit + 1), mixed object/array nesting, braces and brackets inside escaped strings, malformed deep inputs, and invalid UTF-8 over the byte limit.
- Keep the Python and JavaScript error category and accept/reject boundary identical.

This is a research finding and adoption recommendation only. The current runners and protocol were not changed to impose these limits in this batch. The 256 KiB / depth-64 values are proposed defaults requiring owner approval and envelope-schema review, not existing OD-010 requirements.


## Reproducible resource-bound probe

`benchmarks/probe_od010_resource_bounds.py` runs the checked-in Python and JavaScript parser runners in isolated subprocesses against generated accepted vectors. It sweeps nested-array depths 64, 256, 1,024, 2,048, and 4,096, then string payloads of 64 KiB, 256 KiB, 1 MiB, and 4 MiB. Each runtime/case is isolated so a recursion failure or timeout cannot abort the remaining measurements. The probe reports acceptance, elapsed wall time, and a bounded failure tail; timings include process startup and are not SLO measurements.

Source-equivalent micro-probes on Python 3.13.5 and Node 22.16.0 accepted depths through 2,048; both failed at 4,096 with their runtime recursion/stack error. Both accepted a 4 MiB string payload (4,194,312 total JSON bytes). The new checked-in sweep itself has not yet been run from a full repository checkout. Its exact-head CI and local execution remain validation gates.

The proposed 256 KiB payload and depth-64 limits remain owner-review candidates only. This probe measures current behavior; it does not change parser acceptance or define the OD-010 contract.


### Negative-fixture category validation (consolidated)

The deterministic generator now distinguishes two previously misclassified cases. The malformed-escape fixture is a syntactically invalid escape inside an otherwise correctly quoted JSON string; the lone-surrogate fixture is valid JSON whose decoded value contains U+D800. A stdlib preflight asserts those exact categories before corpus generation. The Python runner subprocess uses `sys.executable` so it cannot silently select a different interpreter through PATH. This source correction has not yet been exercised through the full checked-in generator from a full checkout; earlier 1,000-case outcomes do not transfer to this revision.

### Exact resource-boundary and width cases (consolidated)

The isolated subprocess sweep now probes nesting depths 63, 64, and 65 around the proposed depth-64 candidate, and exact UTF-8 raw JSON document sizes 262,143, 262,144, and 262,145 bytes around the proposed 256 KiB candidate. `wire_bytes` counts the complete JSON document including envelope syntax, not only the string payload. The sweep also includes shallow wide arrays and objects with 1,000, 10,000, and 50,000 immediate values/members, because depth and byte length alone do not characterize allocation pressure. These are observational cases only: they do not enforce a bound or establish a normative contract. The expanded sweep has not been executed on this consolidated branch.
- Hashes detect accidental mismatch only; they do not authenticate producers.
- Remaining gates: bounded-depth/size behavior, property-based generation, malformed UTF-8/escape fuzzing, schema validation, and cross-runtime execution in every intended runtime.


The corpus now tests normalization of alternate legal JSON spellings as well as rejection boundaries. This improves parser/canonicalizer fixture coverage but does not close OD-010 or establish production interoperability.
