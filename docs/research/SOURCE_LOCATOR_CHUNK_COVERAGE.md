# Research: source-locator coverage across overlapping document chunks

## Question

When extracted PDF text is split into overlapping chunks, how often does a chunk intersect more than one source-page locator, and what mapping rule preserves all page provenance?

## Source observations

At the inspected `main` revision:

- The PDF parser emits page text segments prefixed with `[Page N]\n` and records each page as a half-open `start_offset` / `end_offset` range in the extracted text.
- `DocumentStore.create_binary()` stores those locators alongside the document source, while `DocumentStore._chunk_ranges()` independently slices the normalized text into 1,200-character chunks with 150-character overlap.
- Chunk rows persist document-relative character offsets, but do not persist a page-locator association. The association can be derived by interval intersection.

This is a source-level observation. It does not establish a broken citation or provenance defect in any current UI/API consumer.

## Probe

Run:

```sh
python benchmarks/probe_source_locator_chunk_coverage.py
```

The standard-library-only probe mirrors the PDF page-segment layout and current chunk-range algorithm. It measures five synthetic page-length distributions (short, medium, chunk-sized, long, and mixed). For each chunk it records every page locator intersecting the chunk, the number of pages, and characters belonging to separators rather than page text.

The correct interval relation for half-open ranges is:

```python
locator.start_offset < chunk.end_offset and locator.end_offset > chunk.start_offset
```

A chunk crossing a page boundary must retain all intersecting page locators; choosing only the first or last page would lose provenance for part of the passage.

## Interpretation

The probe is intended to quantify the shape of the mapping problem, not to claim an implementation failure. On Python 3.13, the five synthetic layouts produced 50 chunks in total; 44 intersected multiple page locators (88%). Per layout: short pages 7/7, medium pages 10/10, chunk-sized pages 9/11, long pages 10/12, and mixed pages 8/10. The maximum pages intersecting one chunk was five in the short-page layout. Page locators and chunk ranges use document-relative Python string offsets, so direct interval intersection is deterministic as long as both are derived from the exact same normalized extracted text. Chunk overlap means the same page can legitimately appear in adjacent chunks. Separator characters may lie between page locators and should not be misattributed to either page.

## Adoption / validation gates

Before adding persisted chunk-to-page mappings or changing citation behavior:

1. Add parser-level fixtures for PDF page boundaries and DOCX paragraph/table locators, including empty pages/parts and normalization.
2. Verify locator offsets against the exact final extracted text after all normalization.
3. Test chunks beginning/ending inside locators, crossing multiple locators, and containing only inter-locator separators.
4. Preserve all intersecting locator identities through retrieval and answer-context packing; do not infer one page from chunk ordinal.
5. Verify source hash and workspace/authorship filtering remain unchanged.
6. Add browser/API citation assertions against exact source page/paragraph identifiers.

No production change is proposed by this synthetic probe.

## Limitations

- Synthetic page strings only; no PDF or DOCX fixture was parsed.
- No production database, retrieval, context packing, citation renderer, ACL/authorship filtering, latency, or memory was exercised.
- The probe mirrors source algorithms and must be refreshed if chunking or parser locator semantics change.
- Results are not a production correctness, UX, or performance claim.

## Scope

Research only. No production runtime, tests, dependencies, API/schema, auth/ACL, workspace policy, or CI workflow changed. No production adoption or merge readiness is claimed.
