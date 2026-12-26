# Raw JSON duplicate-member rejection: cross-runtime probe

## Finding

The R271 canonicalizer receives already-materialized objects. Python's default `json.loads` and Node's `JSON.parse` discard evidence of duplicate object member names and retain the last value. Consequently, two distinct wire documents can collapse to the same in-memory mapping before digest or signature logic sees them.

## Prototype

This research-only prototype adds:
- Python `object_pairs_hook` validation that rejects duplicate names recursively, including escaped-equivalent names such as `"a"` and `"\\u0061"`.
- A dependency-free Node lexical JSON preflight that walks objects and arrays, decodes member-name strings, and rejects duplicate decoded names before invoking `JSON.parse`.
- Regression cases for duplicates at root, nested objects, array elements, escaped-equivalent keys, and valid unique-key documents.

The Node scanner is intentionally a preflight, not a replacement JSON parser. After duplicate detection, the native parser remains responsible for full JSON grammar and value construction.

## Validation and limits

Run:

```bash
pytest -q tests/test_json_duplicate_member_rejection.py
python benchmarks/probe_json_duplicate_members.py
```

This is a bounded prototype, not production integration or cryptographic acceptance. It does not establish canonical wire encoding, signature authenticity, schema validation, parser resource limits, or compatibility across all runtime versions. Production adoption would require fuzzing and adversarial review of the scanner/parser boundary, explicit duplicate-member policy, and integration before any authentication/signature verification that depends on raw JSON.
