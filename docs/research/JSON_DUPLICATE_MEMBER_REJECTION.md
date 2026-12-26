# Raw JSON duplicate-member rejection: cross-runtime probe

## Finding

The R271 canonicalizer receives already-materialized objects. Python's default `json.loads` and Node's `JSON.parse` discard evidence of duplicate object member names and retain the last value. Consequently, two distinct wire documents can collapse to the same in-memory mapping before digest or signature logic sees them.

## Prototype

This research-only prototype adds:
- Python `object_pairs_hook` validation that rejects duplicate names recursively, including escaped-equivalent names such as `"a"` and `"\\u0061"`.
- A dependency-free Node lexical JSON preflight that walks objects and arrays, decodes member-name strings, and rejects duplicate decoded names before invoking `JSON.parse`.
- Regression cases for duplicates at root, nested objects, array elements, escaped-equivalent keys, and valid unique-key documents.
- Explicit resource ceilings shared by both prototypes: at most 1 MiB of UTF-8 input and 128 nested arrays/objects. Python checks both limits before `json.loads`; Node enforces the byte ceiling while collecting stdin chunks and the depth ceiling during lexical traversal.
- Boundary regressions proving the configured maximum is accepted and one unit beyond it is rejected. Both runtimes count the root container as depth 1, so exactly 128 containers are accepted and 129 are rejected.
- A leading UTF-8 BOM is explicitly rejected by both runtimes. Paired regressions feed the exact same `EF BB BF 7B 22 61 22 3A 31 7D` byte sequence to Node stdin and, after strict UTF-8 decoding, to the Python text helper. Node preserves the BOM as U+FEFF with `TextDecoder`'s `ignoreBOM: true` option; both paths reject it.
- Non-standard constants `NaN`, `Infinity`, and `-Infinity` are rejected by both runtimes. Python's permissive default `parse_constant` behavior is overridden with an explicit rejecting callback; Node's lexical scanner already rejects these tokens before native `JSON.parse`. Paired regressions cover all three scalar inputs.

## Validation and limits

Run:

```bash
pytest -q tests/test_json_duplicate_member_rejection.py
python benchmarks/probe_json_duplicate_members.py
```

The Python preflight is a narrow resource-bound check, not a complete JSON lexer; the standard-library parser remains responsible for grammar validation. The Node scanner is likewise a duplicate-member preflight, not a replacement JSON parser. After duplicate detection, the native parser remains responsible for full JSON grammar and value construction.

The limits are prototype policy values, not production defaults or a claim that every workload should use 1 MiB/128 levels. The Node input cap bounds accumulated stdin buffers before decoding; the Python check requires an already-materialized string and therefore cannot prevent the caller from allocating that string upstream. This probe does not establish canonical wire encoding, signature authenticity, schema validation, CPU budgets for wide objects, compatibility across all runtime versions, or production integration. Production adoption needs endpoint-specific size/depth budgets, streaming limits at the transport boundary, adversarial fuzzing, and integration before authentication/signature verification.
