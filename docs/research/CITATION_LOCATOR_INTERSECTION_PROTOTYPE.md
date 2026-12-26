# Citation-to-source-locator intersection prototype

**Status:** research-only prototype. No production citation/API behavior is changed.

## Motivation

The source-locator propagation audit found that PDF page and DOCX paragraph/table-row
locators are persisted with extracted source text, while answer-context citations
currently carry chunk identity and half-open character offsets. A consumer cannot
resolve a chunk citation to parser locator identity from the citation manifest alone.

## Proposed mapping contract

Given a verified source revision and a chunk interval, include every parser locator
whose half-open interval intersects the chunk:

`locator.start_offset < chunk.end_offset AND locator.end_offset > chunk.start_offset`

Each returned match preserves the parser locator metadata and includes the clipped
intersection interval. This matters because one chunk can cross page/paragraph/table
boundaries, and returning only the first match would silently discard provenance.

The prototype binds the mapping result to a lowercase SHA-256 source digest and
validates all offsets as non-boolean integers within the extracted text length.
Malformed or empty intervals fail closed. It does not infer labels from text,
chunk ordinal, filename, or caller-supplied page numbers.

## Files

- `benchmarks/prototype_citation_locator_mapping.py`: pure mapping and deterministic
  result-digest helper; no production imports.
- `tests/test_citation_locator_mapping_probe.py`: boundary, multi-locator,
  DOCX metadata, malformed-range, boolean-offset, and stable-digest regressions.

## Important limits

- This is a pure interval-contract prototype, not a parser/API/browser integration.
- The digest is a binding label in the research result, not proof that a caller
  authenticated the source revision. Production must load locator metadata from the
  same ACL-checked, immutable source revision as the chunk.
- The prototype does not verify semantic support, source authenticity, parser
  correctness, or whether locator metadata itself was tampered with.
- It does not change workspace/authorship checks, answer-time source revalidation,
  citation schema, storage schema, or provider behavior.
- Real PDF/DOCX fixtures and API/browser flows remain necessary before adoption.

## Acceptance gate for production consideration

1. Resolve locator metadata server-side from the same source revision/hash used by
   chunk verification, under existing workspace and authorship checks.
2. Return all intersecting locators and preserve PDF page / DOCX paragraph / table-row
   metadata without synthesizing missing locators.
3. Test single and cross-locator chunks, empty locator sets, truncated context,
   source replacement during answer generation, and unauthorized workspace access.
4. Verify the final citation manifest is bound to the exact source revision and
   revalidated after model generation.
5. Obtain independent review and exact-final-head CI before any integration.

No production source, schema, API, dependency, workflow, or runtime behavior changes.
