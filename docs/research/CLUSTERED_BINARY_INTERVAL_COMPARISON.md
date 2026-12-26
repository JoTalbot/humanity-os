# Clustered binary interval-method comparison

**Status:** exploratory, synthetic methodology research only.  
**Study:** \`synthetic_clustered_binary_interval_comparison_v1\`  
**Base:** \`main\` at \`016b214f317859baf5eccaeb175f1d622d4d8058\`.

## Question and matched estimand

The previous bootstrap studies showed material undercoverage in sparse-event settings and proposed a direct comparison of interval families. This probe compares six methods against the same target: the mean latent positive-label prevalence \`mu\` across independent source clusters. Cluster sizes are fixed independently of latent prevalence, so the row-weighted target equals \`mu\`. Informative-size behavior remains covered by the separate R170 study.

## Methods

- Clopper-Pearson exact binomial interval, treating pooled rows as IID.
- Wilson score interval, also treating pooled rows as IID.
- Jeffreys beta posterior interval, also treating pooled rows as IID.
- Whole-cluster percentile bootstrap, retaining complete cluster sufficient statistics.
- Hierarchical beta-binomial posterior with a low-ICC prior support \`{0.01, 0.05, 0.10}\`.
- The same hierarchical model with a broader ICC prior support \`{0.01, 0.05, 0.10, 0.20, 0.40, 0.60}\`.

The Bayesian posterior marginalizes over a discrete \`mu\` grid and the stated ICC support. Both priors use equal discrete weights; the grid approximation is intentionally explicit and is not a production estimator recommendation.

## Default design and execution

- Prevalence: 0.01, 0.05, 0.30.
- Independent source groups: 10, 20, 40.
- ICC: 0.1, 0.3.
- Cluster sizes: balanced (8 rows per source) and unequal (repeating 4, 8, 16), independent of latent prevalence.
- 100 outer repetitions per scenario; 25 bootstrap repetitions per outer sample.
- 36 scenarios, deterministic seeds, standard-library-only implementation.
- Conservative work estimate: 60,480,000 under the 100,000,000 cap.

The budget includes both hierarchical posterior grids for every outer sample: 31 mean-prevalence points × 3 low-ICC values plus 31 × 6 broad-ICC values (279 likelihood evaluations per group), in addition to cluster generation and bootstrap row visits. At 25 bootstrap replicates, 165 outer repetitions estimate 99,792,000 operations; 166 estimate 100,396,800 and must be rejected by the cap.

Run:

\`\`\`sh
python benchmarks/probe_clustered_interval_comparison.py
\`\`\`

A short smoke run:

\`\`\`sh
python benchmarks/probe_clustered_interval_comparison.py --groups 10 --prevalences 0.01,0.30 --icc 0.1 --outer 10 --bootstrap 10
\`\`\`

## Exploratory results

The original 36-scenario sweep used floor/ceil order-statistic endpoints for the whole-cluster bootstrap. With 25 bootstrap replicates this selected the sample minimum and maximum, rather than interpolated 2.5th and 97.5th percentiles. That implementation over-expanded the bootstrap interval and invalidates the previously reported cluster-bootstrap coverage and width summaries. The endpoint calculation has been corrected to linear interpolation at position `q × (B − 1)`; the corrected full sweep must be rerun before reporting cluster-bootstrap results. The non-bootstrap interval results are unaffected by this correction.

Each scenario has 100 outer repetitions, so the maximum binomial Monte Carlo standard error is 5 percentage points; small differences remain exploratory and are not calibration evidence.

## Interpretation

1. The nominally exact Clopper-Pearson interval is exact only under its IID binomial sampling assumption; it is not an exact interval under source-cluster dependence.
2. Wilson and Jeffreys intervals are also row-IID comparators, not cluster-aware methods. Their relatively narrow intervals do not repair the dependence mismatch.
3. The percentile cluster bootstrap is highly unstable in the sparse scenarios and can have severe undercoverage when outer samples contain no positives.
4. The hierarchical beta-binomial result is prior-sensitive. The broad ICC support increases coverage in these runs, but also substantially widens intervals. This is not evidence that the broad prior is universally calibrated.
5. The simulation does not select a replacement interval. It motivates larger, prior-calibrated studies and validation against a versioned adjudicated corpus.

## Limitations

Synthetic beta-binomial clusters only; no human-labelled or private corpus. The model assumes independent source clusters, correctly specified source grouping, no cross-cluster annotator dependence, and cluster sizes independent of latent prevalence. It does not cover informative cluster sizes, source-lineage graph errors, dataset shift, label noise, multiclass metrics, or evaluator policy. The Bayesian method is a coarse grid approximation with two illustrative priors; posterior prior weights and grid resolution require sensitivity analysis. The 100-outer-replicate coverage estimates have substantial Monte Carlo uncertainty. No production behavior, evaluator, API, schema, dependency, workflow, provider, deployment, or release was changed.
