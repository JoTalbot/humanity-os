# Research: strict DOCX table-row locator cell indices

## Question

Does the parent-side isolated parser boundary require DOCX table-row cell indices to be exact JSON integers, or can Python's numeric equality admit malformed metadata?

## Source finding

At the inspected `main` revision, `src/humanity_os/isolated_document_parser.py` validates each table-row cell using:

```python
cell.get("cell") != index
```

but does not require `type(cell.get("cell")) is int`. In Python, `bool` is a subclass of `int`, and equality also treats `True == 1`, `False == 0`, and `1.0 == 1` as true. Therefore a worker response with `{"cell": true, "text": "B"}` at index 1, or `{"cell": 1.0, "text": "B"}`, passes that comparison. The surrounding validator already uses exact-type checks for other integer metadata such as `table`, `row`, and PDF `page`.

This is a narrow protocol-validation inconsistency. It does not demonstrate an authorization bypass, parser escape, or forged source content. The normal worker currently constructs cell indices with `enumerate()`, so its ordinary output uses integers. The issue concerns malformed or compromised worker output at the trust boundary.

## Prototype

- `benchmarks/probe_docx_locator_cell_index_contract.py` builds a bounded synthetic DOCX worker response and calls the current parent validator.
- The same cases are checked against a candidate strict contract requiring exact cell keys (`cell`, `text`), exact integer type, sequential index equality, string cell text, and the existing 256-cell / 1,000,000-character bounds.
- The production worker constructs each cell as exactly `{"cell": index, "text": value}`. The parent currently accepts extra cell keys because it does not compare the cell object's key set; the candidate rejects unknown fields to keep the protocol closed.
- `tests/test_docx_locator_cell_index_contract_probe.py` covers valid indices, booleans, floats, strings, nulls, wrong/duplicate/skipped indices, malformed text, and size bounds.

Expected probe result: current validator accepts boolean and integral-float indices and ignores unknown extra cell fields; the strict candidate rejects all three malformed shapes. Valid integer indices with the exact two-key shape remain accepted.

## Recommended production correction

In the DOCX cell loop, require all of the following before accepting a cell:

1. `isinstance(cell, dict)`;
2. `set(cell) == {"cell", "text"}`;
3. `type(cell.get("cell")) is int`;
4. `cell["cell"] == expected_index`;
5. `isinstance(cell.get("text"), str)`;
6. `len(cell["text"]) <= MAX_EXTRACTED_CHARS`.

Add parent-boundary regressions for `True`, `False`, `1.0`, and `0.0` so Python's bool/int and float/int equality cannot silently widen the protocol. This research batch does not modify production code.

## Evidence limits

- Source-level finding plus a synthetic worker-response probe; no real DOCX file or bubblewrap worker was executed.
- The probe exercises the current parent validator only when run in the repository test environment.
- No parser exploit, source-text forgery, ACL bypass, API behavior, production impact, performance, or capacity claim is made.
- No local pytest/Ruff or GitHub Actions run was executed in this connector-only batch.

## Scope

Research benchmark/probe, focused tests, research documentation, and `BOARD.md` only. No production parser, API, schema, dependencies, workflow, auth/ACL, provider, runtime, deployment, release, or `main` changes. Agent 5 does not merge.
