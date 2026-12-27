# OCR confidence calibration — research prototype

## Research question

Can Tesseract confidence values be interpreted as probabilities that recognized
text is correct? Not without empirical calibration against human-verified
outcomes. The current product documentation correctly treats mean word
confidence as a heuristic, not proof of correctness.

## Prototype

`benchmarks/prototype_ocr_confidence_calibration.py` accepts only:
- a bounded language tag;
- a confidence percentage in the inclusive 0–100 range;
- a boolean correctness label independently assigned by a human.

It reports overall and per-language reliability bins, expected calibration
error (ECE), maximum calibration error (MCE), Brier score, and a two-sided
95% Wilson score interval for observed accuracy in each occupied bin. Empty
bins retain null accuracy and interval fields. It does not accept OCR text,
emit source text, or connect to the production OCR path. The input is capped
at 5,000 samples, 64 distinct normalized language tags, and 50 bins. The
language-cardinality limit also bounds the worst-case per-language output to
3,200 reliability-bin records.

## Interpretation

- ECE is the sample-weighted absolute gap between mean confidence and observed
  accuracy within fixed-width bins. It depends on bin count and sample mix.
- MCE is the largest occupied-bin gap and is especially sensitive to small bins.
- Brier score is the mean squared error between confidence probability and the
  binary correctness label; lower is better.
- The Wilson interval quantifies binomial sampling uncertainty around the
  observed accuracy in a bin. Small bins correctly produce wide intervals;
  this interval is not a confidence interval for ECE or a guarantee that the
  corpus is representative. The simple interval assumes independent Bernoulli
  outcomes, an assumption that can fail for correlated words from the same page.
- A low aggregate ECE does not establish calibration for every language,
  document type, token length, scan condition, or confidence range.
- Word-level confidence and page-level correctness are different units. Labels
  must be defined at the same unit as the confidence score being evaluated.

## Proposed validation protocol

1. Build a private, human-labeled corpus stratified by language, scan condition,
   document class, and token length.
2. Preserve the exact Tesseract confidence unit and label protocol; do not mix
   word-level scores with page-level labels.
3. Split calibration and evaluation data by document, not by token, to prevent
   near-duplicate leakage.
4. Report per-language reliability diagrams, ECE/MCE, Brier score, sample
   counts, Wilson intervals, and confidence histograms. For clustered
   document-level data, use document-cluster bootstrap intervals rather than
   treating every word as independent before setting operational thresholds.
5. Validate on a held-out corpus and compare against the uncalibrated baseline.
   Any calibration transform must be fit only on the calibration split.
6. Keep confidence advisory. Critical fields (dates, amounts, identifiers,
   names) still require field-specific exact-match evaluation or human review.

## Status and limitations

This is a synthetic, research-only metric implementation. No real-world OCR
corpus was supplied, no confidence transform is fitted, and no product
accuracy or calibration claim is made. The production evaluator, OCR parser,
runtime, schema, and release gates are unchanged. Adoption requires a
representative private corpus and independent review.
