# OCR Grapheme-Aware Metrics — Research Prototype

## Research question

Does code-point CER understate recognition errors when a visible user-perceived character consists of multiple Unicode code points?

## Finding

The existing OCR evaluator normalizes with NFKC + casefold and computes CER over Python string iteration (Unicode code points). This is a valid and reproducible convention, but it is not a count of user-perceived characters. For example, an emoji ZWJ sequence such as `👩‍💻` consists of three code points but one grapheme cluster. Replacing the laptop sequence with a microscope sequence is therefore one substitution over three code points (CER 33.3%) but one substitution over one grapheme cluster (CER 100%).

Combining diacritics that NFKC composes, such as `a + COMBINING ACUTE ACCENT`, do not demonstrate a difference after the current normalization. Tests should preserve this nuance rather than imply all decomposed accents affect production CER. Some scripts and marks remain multi-code-point clusters after normalization and merit corpus-based measurement.

## Prototype

`benchmarks/prototype_ocr_grapheme_metrics.py` compares code-point and grapheme-cluster edit distance with identical NFKC/casefold/whitespace normalization. It reports separate numerators and denominators and keeps the existing production metric untouched.

The dependency-free segmenter is intentionally an approximation covering combining marks, variation selectors, emoji modifiers, ZWJ sequences, regional-indicator pairs, CRLF, and Hangul composition. It is **not a complete implementation of Unicode Standard Annex #29**. Do not use it for production scoring or claim Unicode conformance. A production candidate should use a maintained UAX #29 implementation and pin its Unicode-data version.

## Synthetic result

For reference `👩‍💻` and recognition `👩‍🔬`:

| Unit | Errors | Reference units | CER |
|---|---:|---:|---:|
| Code point | 1 | 3 | 33.3% |
| Grapheme cluster | 1 | 1 | 100% |

This is a constructed illustration, not an OCR accuracy measurement. The difference is a denominator convention, not evidence that grapheme CER is universally the better single metric.

## Recommended evaluation design

1. Preserve code-point CER for compatibility and historical comparability.
2. Add grapheme-cluster CER as a parallel diagnostic, never silently replace code-point CER.
3. Publish both error counts and reference denominators; report per-language and per-script distributions.
4. Include NFC/NFD pairs, Ukrainian combining marks, Indic virama/conjunct sequences, Hangul Jamo, emoji modifiers, ZWJ sequences, and regional-indicator flags in the conformance corpus.
5. Before production adoption, replace the prototype segmenter with a maintained UAX #29 implementation, validate it against the official GraphemeBreakTest data for the pinned Unicode version, and benchmark worst-case latency/memory under the existing input ceilings.
6. Do not infer confidence calibration or critical-field correctness from either CER variant.

## Validation boundary

No real OCR corpus was available. No production evaluator, dependency, runtime, API, schema, release gate, or workflow is changed. The prototype is research-only and bounded to 100 pages, 3,000 normalized characters per page, and 20,000 total normalized characters. Its segmentation behavior is explicitly incomplete.

## Unicode reference and conformance gap

The current Unicode Standard Annex #29 is revision 49 for Unicode 18.0.0. It defines default grapheme-cluster segmentation and distinguishes extended grapheme clusters from legacy clusters. The extended rules include spacing marks (GB9a), prepend characters (GB9b), Indic conjunct behavior (GB9c), emoji ZWJ sequences (GB11), and regional-indicator pairing (GB12/GB13). This prototype does not implement all of those property-driven rules: in particular, it lacks complete Grapheme_Cluster_Break property data, GB9a/GB9b/GB9c, control-boundary handling, and the full Extended_Pictographic condition. Its ZWJ joining heuristic is intentionally broader than the normative rule. These omissions are why the module is explicitly labeled an approximation.

Normative reference: [Unicode Standard Annex #29 — Unicode Text Segmentation, revision 49](https://www.unicode.org/reports/tr29/tr29-49.html). Before claiming conformance, run the matching official GraphemeBreakTest corpus and record the Unicode version. The official test data and rules should be pinned together; results from an older Unicode release are not sufficient evidence for Unicode 18 behavior.
