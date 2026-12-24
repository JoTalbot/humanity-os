# OCR page-aggregation bias: micro versus macro CER

**Status:** research-only synthetic experiment; no production change recommended.

## Question

Can corpus-level character error rate (micro CER) hide severe failures on short pages when the corpus contains a few long pages? The current evaluator aggregates character edit counts and reference-character counts across all samples. This is conventional corpus CER, but it weights pages in proportion to their reference length.

## Current behavior

`src/humanity_os/ocr_evaluation.py::_metrics` sums page-level edit distances and reference lengths before dividing. `evaluate_samples` groups by language, but the per-language metrics use the same character-weighted aggregation. The output does not expose per-page CER distribution, macro page CER, or a page failure fraction.

The repository's `docs/OCR_EVALUATION.md` already asks operators to record worst pages and critical-field errors. This probe quantifies why a single corpus aggregate is not enough to describe page-level reliability.

## Method

`benchmarks/probe_ocr_page_aggregation_bias.py` creates three deterministic fixtures. Each clean page has identical reference and recognized text. Each failed page has a fully substituted recognized string. It computes:

- **Micro CER:** total edit distance / total reference characters, matching the evaluator's aggregation contract.
- **Macro page CER:** unweighted mean of per-page CER.
- **Page failure fraction:** share of pages with CER >= 50%.
- **95% percentile bootstrap interval:** resampling pages with replacement, 5,000 replicates, fixed seed `20261224`.

No OCR engine, private corpus, or project dependency is used.

## Results

Python standard library; deterministic synthetic fixtures:

| Scenario | Pages | Micro CER | Macro page CER | Pages >=50% CER | Macro 95% bootstrap interval |
|---|---:|---:|---:|---:|---:|
| 90 clean pages × 1,000 chars + 10 fully failed pages × 10 chars | 100 | 0.110988% | 10.000000% | 10/100 (10%) | 5%–16% |
| 1 clean page × 3,000 chars + 9 fully failed pages × 10 chars | 10 | 2.912621% | 90.000000% | 9/10 (90%) | 70%–100% |
| 95 clean pages × 1,000 chars + 5 fully failed pages × 200 chars | 100 | 1.041667% | 5.000000% | 5/100 (5%) | 1%–10% |

The first scenario is the clearest warning: conventional micro CER is approximately 0.11%, while one in ten pages is completely wrong. The metrics answer different questions, not competing definitions of the same contract.

## Interpretation and recommendation

1. Keep conventional micro CER/WER unchanged for comparability with OCR literature and existing release targets.
2. When a representative private corpus becomes available, report page-level CER distribution (at least median, p90/p95, maximum) and a predeclared page-failure rate alongside micro CER.
3. Compute uncertainty intervals by resampling the true independent unit. If multiple pages come from one document, bootstrap documents rather than pages to avoid falsely narrow intervals from correlated pages.
4. Stratify by language, scan condition, and document family before combining results. A global average can hide both short-page failures and subgroup failures.
5. Do not set new release gates from these synthetic values. Choose thresholds only after owner-approved, human-transcribed representative corpus evidence and an explicit page-level acceptance policy.

## Limitations

- Fully synthetic substitution errors exaggerate a simple failure mode; real OCR errors are heterogeneous.
- The bootstrap interval is illustrative and assumes independent page sampling. Real multi-page documents require cluster-aware sampling.
- No production evaluator behavior, OCR accuracy, scanner quality, latency, or confidence calibration was measured.
- No runtime, tests, dependencies, API/schema, CI workflows, or release thresholds were changed.

## Reproduction

```bash
python benchmarks/probe_ocr_page_aggregation_bias.py
```
