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


### Exact proposed-boundary cases — 2026-12-24

The resource sweep now includes nesting depths 63, 64, and 65 around the proposed depth-64 value, plus exact raw-document byte sizes 262,143, 262,144, and 262,145 around the proposed 256 KiB value. Each result reports the actual UTF-8 wire-document byte count, including JSON envelope syntax; this avoids confusing string payload length with total bytes on the wire. These are observational boundary probes only: no limit is enforced, and the values remain owner-review proposals. The expanded checked-in sweep has not been executed in this batch; exact-head CI and full-checkout execution remain pending.


### Shallow-width resource cases — 2026-12-24

The resource probe now complements nesting-depth and raw-document byte cases with shallow wide values: arrays containing 1,000 / 10,000 / 50,000 scalar elements and objects containing the same number of members. Each runtime result reports the generated raw JSON byte count and immediate node/member count. These cases help distinguish depth limits from width-driven allocation and canonicalization costs.

The probe still does not measure peak RSS, aggregate decoded-string bytes, concurrent admission, or production envelope limits. Each case is isolated in a subprocess with a 30-second timeout. The newly added wide cases have not been executed in a full checkout; no acceptance, latency, or memory result is claimed. A future production contract should separately bound raw bytes, depth, total nodes, object members, string bytes, and canonical output bytes before expensive materialization.
