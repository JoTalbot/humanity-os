# OCR document-cluster bootstrap — research prototype

## Motivation

The confidence-calibration prototype reports Wilson intervals for observed
accuracy inside reliability bins. Those intervals use a binomial model that
assumes independent outcomes. OCR words from the same page or document are
often correlated, so treating every word as an independent observation can
understate uncertainty.

## Prototype

`benchmarks/prototype_ocr_document_cluster_bootstrap.py` accepts only:
- a bounded opaque document identifier;
- a language tag;
- a confidence percentage in [0, 100];
- an independently assigned boolean correctness label.

It resamples whole documents with replacement and recomputes overall ECE and
Brier score. It reports two-sided 95% percentile intervals, the point
estimates, document/sample counts, replicate count, and seed. No OCR source
text is accepted or emitted, and no production OCR path is called.

## Bounds and reproducibility

- At most 5,000 labeled samples and 500 distinct documents.
- Between 100 and 2,000 bootstrap replicates.
- At most 2,000,000 sample evaluations across all replicates.
- Fixed-width bins are limited to 2–50.
- A caller-supplied 32-bit seed makes the synthetic bootstrap deterministic.

The work cap is enforced incrementally before each selected cluster is
appended. Highly imbalanced document sizes can make a replicate larger than
the original sample count; the guard prevents a rejected cluster from being
materialized before the cumulative evaluation budget is checked.

## Interpretation

- The resampling unit is the document, not the token. All labeled observations
  from a selected document move together in each replicate.
- The percentile intervals estimate sampling variability under an
  exchangeable-document assumption. They do not correct selection bias,
  annotation bias, domain shift, or a non-representative corpus.
- Few independent documents yield unstable intervals even when each document
  contains many words. The number and diversity of documents must be reported.
- ECE remains dependent on bin count and sample mix; bootstrap intervals do
  not remove this estimator sensitivity.
- These intervals are not a substitute for held-out document-level evaluation
  or field-specific exact-match checks.

## Validation protocol

1. Define the document as the independent sampling unit before labeling.
2. Split calibration and evaluation data by document, never by token.
3. Keep confidence and correctness labels at the same unit (for example,
   word-level confidence with word-level correctness).
4. Report document counts and the distribution of words per document alongside
   point estimates and cluster-bootstrap intervals.
5. Compare against the existing Wilson binomial intervals; materially wider
   cluster intervals are evidence that within-document dependence matters.
6. Use a held-out corpus and independent review before considering any
   operational threshold or calibration transform.

## Status

This is a synthetic, research-only diagnostic. No real OCR corpus was
provided, no calibration transform is fitted, and no product accuracy claim is
made. Production OCR evaluation, parser, runtime, schema, dependencies, and
release gates remain unchanged.
