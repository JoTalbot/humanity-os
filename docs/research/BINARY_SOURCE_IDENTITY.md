# Binary source identity versus extracted-text deduplication

## Research question

Can two different original PDF/DOCX files be treated as the same document when
their normalized extracted text is identical, and what happens to the second
file's source provenance?

## Current-main source audit

Audited against `main` HEAD `51e506e4ebec76483f5a35fcd90bbf57309f4f65`.

1. `document_parsers.parse_document()` calculates `source_sha256` from the
   original bytes before format-specific parsing.
2. DOCX extraction reads paragraph and table-row text. Core document metadata
   such as the DOCX title is not included in extracted text.
3. `DocumentStore.create_binary()` normalizes extracted text and calculates
   `content_hash = SHA256(normalized_text)`.
4. The `documents.content_hash` column is `UNIQUE`. The retained original
   bytes and their `source_sha256` are inserted into `document_sources`
   only after the document row is inserted.
5. A uniqueness conflict is converted to
   `ValueError("A document with identical content already exists")`.
6. Existing contract tests intentionally reject repeated extracted text,
   while `docs/DOCUMENT_INTELLIGENCE.md` explicitly says identical normalized
   content is rejected.

## Concrete implication

Two DOCX files can contain the same paragraphs and table rows but different
metadata or other non-extracted package content. Their original byte hashes
can differ while their extracted text hash is equal. Under the current schema,
the second upload is rejected before its `document_sources` row is created.
The first file's bytes, parser metadata, and source hash remain the sole
retained original for that extracted-text identity.

This is consistent with the documented deduplication contract. It is not,
by itself, evidence of data corruption or a production defect. It does mean
that the current identity model is **content-centric**, not **source-file
centric**.

## Prototype

`benchmarks/probe_binary_source_identity.py` creates two DOCX fixtures with
identical extracted paragraph text and different core-property titles. It
checks the source hashes and exercises `DocumentStore.create_binary()`,
then reports the number of persisted documents and source records.

Run from the repository root:

```sh
python benchmarks/probe_binary_source_identity.py
```

The probe substitutes the in-process parser in the same manner as the
existing DocumentStore persistence-contract tests. It deliberately does not
validate the bubblewrap worker boundary.

## Design trade-off

| Model | Deduplication key | Consequence |
|---|---|---|
| Current content-centric | normalized extracted-text SHA-256 | avoids repeated searchable content; only the first binary source/provenance is retained |
| Source-centric | original-byte SHA-256 | permits distinct source files with identical extracted text; requires a policy for duplicate searchable chunks |
| Dual identity | source SHA-256 plus extracted-text SHA-256 | preserves each source artifact while allowing shared/aliased extracted content; requires a source-artifact relation and explicit provenance selection |

A dual-identity design is the most expressive, but it adds schema, export/import,
deletion, ACL/authorship, citation, and UI semantics. It should not be introduced
as a small deduplication tweak.

## Recommendation

Keep the existing behavior until product semantics are decided. Before changing
it, decide whether HUMANITY ONE treats a document as (a) unique normalized
knowledge text or (b) an individual uploaded source artifact. If both concepts
matter, model source artifacts separately from extracted document content and
define how citations choose an artifact when multiple originals share one
extraction.

## Evidence limits

- Source audit is against the exact main SHA listed above.
- The checked-in probe was added but **not executed in this batch** because
  Python/data-analysis execution was unavailable.
- No production incident, frequency, user impact, or corpus-level duplicate
  rate is claimed.
- No runtime, tests, schema, API, dependencies, auth/ACL, or CI workflow was
  changed. This is research-only; no production recommendation is implemented.
