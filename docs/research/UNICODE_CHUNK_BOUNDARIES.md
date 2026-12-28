# Research: Unicode grapheme integrity at document chunk boundaries

## Question

Does the current fixed-character chunker preserve user-perceived Unicode grapheme clusters when a chunk boundary lands inside a combining sequence, emoji ZWJ sequence, modifier sequence, regional-indicator flag, or variation-selector sequence?

## Source observation

At the inspected `main` revision `aed43c93e3d4a06bdae5c044da226283d58f90a0`, `DocumentStore._chunk_ranges()` slices Python strings at a maximum of 1,200 code points, optionally moving the end to a newline in the latter half of the chunk. It then overlaps the next chunk by 150 code points. Offsets and hashes are based on Python string slices.

Python string offsets are code-point offsets, not grapheme-cluster offsets. Exact code-point provenance can remain internally consistent even when a visible grapheme is split between adjacent chunk texts.

## Probe

Run:

```sh
python benchmarks/probe_unicode_chunk_boundaries.py
```

The standard-library-only probe mirrors the current range algorithm and places five multi-code-point grapheme patterns exactly across the first 1,200-code-point boundary: combining acute accent, emoji ZWJ sequence, skin-tone modifier, regional-indicator flag, and variation selector. It reports chunk ranges and boundaries detected by a deliberately narrow set of Unicode continuation rules.

## Findings

The current fixed-code-point strategy can end a chunk after the base code point but before a combining mark or later sequence component. The overlap means the following chunk often contains the complete grapheme as well, but it does not prevent the preceding chunk from ending with a visually incomplete fragment. This can affect snippets, ranking features, copy/paste UX, and any downstream consumer that treats chunks as standalone text.

The probe's detector is intentionally not a full implementation of Unicode Standard Annex #29. It is a targeted counterexample set, not a general grapheme segmentation library or a production defect report.

## Recommendation

For a future implementation change, consider moving chunk boundaries to the nearest safe grapheme boundary while preserving the existing maximum-size and overlap invariants. If a grapheme itself exceeds the maximum, define an explicit fallback. Keep persisted offsets in the existing Python code-point coordinate system unless the API and provenance contract are deliberately versioned; grapheme-aware boundary selection does not require changing offset units.

Before production adoption, validate the implementation against the Unicode grapheme-break test data (UAX #29), long combining runs, regional-indicator parity, emoji tag sequences, CRLF normalization, and source citation offset/hash invariants. Measure the maximum chunk-size overshoot or reduction caused by boundary adjustment. Do not change retrieval ranking or workspace/authorship filtering as part of this work.

## Limitations

- Synthetic strings are used; no private or user documents are read.
- The probe mirrors the inspected algorithm rather than importing production code, so source drift can invalidate the comparison.
- The detector covers selected continuation patterns only; it does not implement full extended grapheme cluster segmentation.
- No latency, memory, retrieval relevance, accessibility, or end-to-end citation correctness benchmark is claimed.

## Scope

Research-only. No production runtime, API, schema, tests, dependencies, authentication, workspace policy, or CI workflow changed. No external model/provider or outbound data processing is used. No production adoption or readiness claim is made.
