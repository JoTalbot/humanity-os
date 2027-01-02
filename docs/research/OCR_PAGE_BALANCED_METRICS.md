# OCR Page-Balanced Metric Diagnostics — Research

## Question

Can the current corpus-level CER/WER conceal a small number of severely misrecognized pages?

## Finding

`src/humanity_os/ocr_evaluation.py` computes edit errors and reference denominators across all pages before dividing. This is a valid micro-average and should remain available: it estimates the error rate over all characters/words in the corpus. It is not a page-balanced quality measure. A long clean page can dominate the denominator and make a short page with a complete recognition failure contribute very little to the headline score.

The evaluator also reports language-level micro-averages, but not the page-level distribution or worst-page tail. Thus a release gate based only on overall/per-language micro CER/WER can hide concentrated failures.

## Prototype

`benchmarks/prototype_ocr_metric_diagnostics.py` adds research-only diagnostics alongside, not instead of, micro metrics:

- overall and per-language micro CER/WER (same edit-distance definitions);
- arithmetic macro mean of per-page CER/WER, giving each page equal weight;
- worst-page CER and WER distributions ranked independently, because the page with the largest character error rate need not have the largest word error rate;
- deterministic page indexes and per-page reference character/word denominators in both tails, with no source text echoed.

The synthetic regression uses one 1,000-character perfect page and one short page with complete character substitution. The corpus micro CER is below 1%, while macro page CER is 50% and worst-page CER is 100%. A second constructed example proves that CER and WER tails can identify different pages. These are counterexamples, not measured product results.

## Interpretation and proposed evaluation policy

1. Keep micro CER/WER for corpus-volume-weighted accuracy.
2. Report macro page CER/WER and independent worst-page CER/WER tails beside micro metrics; do not collapse them into one score.
3. Apply release gates per document class and language, and inspect page-level tails rather than only aggregate means.
4. Treat page metrics as diagnostics when page lengths vary substantially; macro averaging can over-weight tiny pages, so report page character/word denominators with any operational report.
5. Evaluate critical fields (dates, amounts, identifiers, names) with a separately annotated exact-match dataset and field-level recall/precision. CER/WER cannot establish correctness of a critical value.
6. Do not infer calibrated probability from Tesseract's mean word confidence. Confidence calibration requires labeled examples, reliability diagrams / expected calibration error, and held-out validation by language and scan condition.

## Limits

No real-world corpus was available; no production accuracy, release readiness, or confidence calibration is claimed. The prototype follows the production evaluator's whitespace-token WER semantics: punctuation-only non-empty text is still one token (and can therefore produce a word error). Because non-empty reference text is required, the zero-reference-word denominator fallback is defensive rather than reachable for valid samples. The prototype is not wired into the production evaluator or CI release gates. The current evaluator remains unchanged. Follow-up adoption requires repository test/CI, representative human-transcribed private corpus, and review of how short pages should be weighted.
