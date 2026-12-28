# Research: source-locator propagation into answer citations

## Question

The PDF/DOCX parser records page, paragraph, and table-row source locators. Do those locators survive the retrieval and answer-citation path, or are they only available through the original source-file read path?

## Scope and inspected revision

Source audit of `main` at `de84efd890c52a52f520bb9820ba4789b60f9337` (2026-12-24). This is a static call-path audit, not a runtime reproduction or a claim that the current UI renders incorrect citations.

## Data-flow findings

1. **Parsing creates structured locators.** `document_parsers.py` returns `ParsedDocument.source_locators`. PDF entries use `kind=pdf_page`, page number, and half-open document-text offsets. DOCX entries identify paragraphs or table rows and carry corresponding offsets (plus table/cell metadata for rows).
2. **Binary ingestion persists them.** `DocumentStore.create_binary()` serializes locators into `document_sources.source_locators_json`. The source-file read path decodes this field and exposes it as `source_locators`; the authenticated `GET /v1/documents/{document_id}/source` route uses `get_source_file()`.
3. **Chunk retrieval uses a separate record.** `DocumentStore.prepare_context()` selects matching `document_chunks`. The chunk rows contain document-relative `start_offset` and `end_offset`, but the retrieval path does not join `document_sources` or attach locator intersections.
4. **Answer-time source revalidation is chunk-only.** `DocumentAnswerService.answer()` calls `get_source_chunk()` after provider generation and verifies the stored document/chunk hashes and offsets. `get_source_chunk()` selects document and chunk metadata; it does not select `source_locators_json`.
5. **The answer citation payload is chunk-level.** The returned `citations` contain citation ID, document ID, filename, document/chunk hashes, chunk ID, and chunk offsets. The page/paragraph/table-row locator identities are not included in that payload.

## Finding

There are two distinct provenance surfaces:

- Original-source retrieval can expose parser locators through `get_source_file()`.
- Answer citations are currently anchored to stored text chunks and their offsets, without an explicit mapping to parser locator identities.

Therefore a caller that only receives an answer's `citations` cannot resolve the citation to a PDF page or DOCX paragraph/table row from that payload alone. This is a source-level API-contract gap, not proof of a broken visible citation: a consumer could independently fetch the source-file metadata and calculate intersections, and this audit did not establish whether every downstream consumer needs page-level locators.

## Recommended research-to-implementation contract

For a future, separately reviewed implementation:

1. Reuse the half-open interval rule from the chunk/source-locator coverage research: `locator.start_offset < chunk.end_offset and locator.end_offset > chunk.start_offset`.
2. Resolve locator intersections from the same stored source row and exact document revision/hash used by `get_source_chunk()`; do not derive page identity from chunk ordinal.
3. Return all intersecting locators, not just the first page. Preserve PDF page and DOCX paragraph/table-row identifiers and relevant table cell metadata.
4. Keep source locator reads behind the same workspace and resource-authorship checks as the parent document and chunk. Missing source metadata should not silently produce fabricated page labels.
5. Revalidate source hash, locator data, and chunk identity after provider generation, or bind them to a stable immutable source revision. Do not trust locator data supplied by a caller.
6. Add parser fixtures and end-to-end API/browser assertions for single-locator, cross-page, cross-paragraph, table-row, empty-locator, truncated-context, and source-changed-during-generation cases.

## Evidence boundaries

- Static inspection only: `document_parsers.py`, `documents.py`, `answering.py`, and the `GET /v1/documents/{document_id}/source` route in `app.py`.
- No actual PDF/DOCX fixture was parsed in this batch.
- No API request, browser rendering, ACL matrix, concurrent source mutation, latency, or memory benchmark was executed.
- No production defect, security bypass, or user-visible failure is asserted.
- No production code, tests, schema, dependencies, API, auth/ACL, CI workflows, or runtime behavior changed.

## Status

Research-only. This note complements (but does not duplicate) the synthetic chunk/page interval experiment in PR #1827: that probe establishes why a chunk may intersect multiple locators; this audit traces whether those locators are carried through the answer citation contract.
