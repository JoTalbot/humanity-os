# OD-010 follow-up: canonical JSON interoperability profile

**Status: research only. No runtime integration or execution authority is granted.**

## Question

Can the OD-010 execution envelope use one deterministic payload digest across HUMANITY OS, PICKLANG and PROLEPSIS/WEAVE without silently assuming that three similarly named "canonical JSON" implementations are interchangeable?

## Source snapshots

- HUMANITY OS OD-010 prototype: `benchmarks/prototype_execution_envelope.py`, source blob `e3a2b6a0498fb7a732c19105d82cf91d67c1d951` on Agent 5 PR #2065. Its `canonical_json_bytes()` uses sorted keys, compact separators, UTF-8, `ensure_ascii=False`, and `allow_nan=False`.
- PICKLANG: `durable_weave/cas.py`, source blob `c6f696370cb0905bbac45cf6140e0834c7f64494`. Its `canonical_json()` uses the same sorting/separator/UTF-8 options but leaves Python's default `allow_nan=True`.
- PROLEPSIS/WEAVE: `prolepsis/canonical.py`, source blob `8827fa56f79d8f0e07ad2e64b720df13754811c5`. C22 allows null, bool, arbitrary-precision int, string, list and map; rejects floats; sorts keys by Python Unicode code point.
- HUMANITY OS current default-branch snapshot used for the comparison: `6776bbc6db493760a46d1904b24ce01201542716`.

These are source audits, not executions of the external projects' runtimes.

## Findings

### 1. Generic serializer equivalence is false

The implementations share a compact sorted-key shape, but their domains differ:

| Case | HUMANITY OS prototype | PICKLANG CAS | WEAVE C22 |
|---|---|---|---|
| Ordinary string / integer / bool / list / map | accepts | accepts | accepts |
| Float such as `1.0` | serializes | serializes | rejects |
| NaN / Infinity | rejects at dump | emits non-standard `NaN` / `Infinity` tokens by default | rejects |
| Arbitrary-precision integer | serializes | serializes | serializes |
| Integer above JavaScript safe range | serializes exactly | serializes exactly | serializes exactly |
| Map key ordering | Python code point | Python code point | Python code point |

The serializers therefore cannot be described as generally interchangeable. In particular, PICKLANG's generic helper can emit tokens that are not valid JSON, and WEAVE intentionally has a different numeric type contract.

### 2. The current OD-010 envelope is a much narrower domain

The inspected envelope schema has exact, fixed ASCII property names. Its values are strings, a bounded tool list, artifact metadata and non-negative integer byte sizes capped at 10 MiB. It has no float field and no arbitrary extension map. For that restricted domain, the three source-derived Python serialization models emitted identical UTF-8 bytes and the same SHA-256 digest for a representative envelope containing Cyrillic, emoji, NFC and NFD text:

- Canonical payload length: **578 bytes**
- SHA-256: `1e5f600e73f8b958dc2df475e5616ae7b49d3691081be95e1c165e6d6d962b0a`
- Serializer model parity: HUMANITY OS = PICKLANG = WEAVE

This is a deterministic fixture result, not proof of Rust/JavaScript runtime parity or production performance.

### 3. RFC 8785 is useful prior art, but not a drop-in replacement

RFC 8785 (JCS) defines a hashable JSON representation with ECMAScript number serialization and UTF-16 code-unit ordering for object property names. That differs from WEAVE C22, which deliberately rejects floats, allows arbitrary-precision integers, and sorts by Python code point. A generic JCS switch would therefore change the WEAVE v1 canonical-value contract.

The current OD-010 envelope does not need arbitrary object-key ordering: its schema keys are fixed ASCII. A versioned, schema-restricted canonicalization profile is smaller and safer than pretending all three generic serializers implement JCS.

Reference: [RFC 8785](https://www.rfc-editor.org/rfc/rfc8785.html), especially §§3.1–3.2.3.

### 4. Wire parsing has a separate ambiguity

The Agent 5 prototype CLI currently calls `json.loads()` without `object_pairs_hook`. Python's default parser silently keeps the last occurrence of a duplicate object property. Once parsed into a dict, the validator cannot discover that the original wire payload contained duplicates. The payload digest is not an authentication mechanism, but duplicate-key acceptance still leaves the protocol with ambiguous wire semantics.

A strict envelope parser should reject duplicate keys before validation, reject floating-point / NaN / Infinity tokens, reject lone surrogates, and bound integer values to a cross-runtime safe range. The current schema's artifact-size cap is already far below that range.

## Probe

`benchmarks/probe_execution_envelope_canonicalization.py` is a standard-library-only source-derived compatibility probe. It checks:

1. Equal bytes and digest for a valid envelope-shaped fixture.
2. Unicode preservation without normalization.
3. Duplicate wire-property rejection in a proposed strict parser.
4. Float / non-finite-number differences.
5. Unsafe integer rejection.
6. The code-point versus UTF-16 ordering difference for arbitrary non-ASCII keys, explicitly outside the fixed envelope schema.
7. Lone-surrogate rejection.

The probe models the inspected Python serializer contracts. It does **not** import or execute PICKLANG, PROLEPSIS, the Rust second runtime, JavaScript, or the HUMANITY OS application. Cross-runtime conformance remains unproven.

## Recommendation

For OD-010 v0.1:

- Freeze the envelope schema with exact field sets and fixed ASCII keys; do not accept arbitrary extension maps.
- Define all numeric fields as bounded non-negative safe integers; do not permit floats.
- Specify UTF-8, no insignificant whitespace, recursive ASCII-key sorting, preserved Unicode code points (no normalization), and exact string escaping.
- Reject duplicate JSON properties at parse time, plus non-JSON constants, floats and lone surrogates.
- Keep SHA-256 as a consistency/content digest only. It is not a signature, producer identity proof, authorization grant or anti-replay token.
- Before any adapter integration, run the same golden byte/digest vectors through the actual PICKLANG and WEAVE Python/Rust/JS implementations and require byte equality; record each runtime and version.

If future protocol versions introduce arbitrary extension maps, non-safe integers or floats, define a new versioned canonicalization contract rather than silently widening v0.1.

## Validation boundary

The source-derived probe is intended to run with:

```bash
python benchmarks/probe_execution_envelope_canonicalization.py --self-test
```

No production runtime, schema, API, authorization, dependencies, CI workflow, or external runtime was changed. OD-010 remains Open; authenticated identity binding, actual cross-runtime conformance, replay/failure behavior, and independent security review remain separate gates.
