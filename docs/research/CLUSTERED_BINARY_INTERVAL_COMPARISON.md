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
- 80 outer repetitions per scenario by default; 25 bootstrap repetitions per outer sample.
- The recorded independent 100-repetition reproduction below is historical analysis using SciPy beta quantiles, not execution of the committed probe or its capped default.
- 36 scenarios, deterministic seeds, standard-library-only implementation.
- Conservative default work estimate: 97,536,000 under the 100,000,000 cap.

The budget includes both hierarchical posterior grids for every outer sample: 31 mean-prevalence points × 3 low-ICC values plus 31 × 6 broad-ICC values (279 likelihood evaluations per group), in addition to cluster generation and bootstrap row visits. It also includes the four worst-case beta quantiles used by the Clopper-Pearson and Jeffreys intervals. Each quantile performs 64 bisection evaluations; each regularized-beta evaluation performs at most 200 continued-fraction iterations. This charges 4 × 64 × 200 = 51,200 additional work units per scenario/outer sample. The quantile term is charged once per scenario rather than once per group because the pooled row count is used. At 25 bootstrap replicates, 82 outer repetitions estimate 99,974,400 operations; 83 estimate 101,193,600 and must be rejected by the cap. The default is therefore 80 outer repetitions (97,536,000 estimated work units).

Run:

\`\`\`sh
python benchmarks/probe_clustered_interval_comparison.py
\`\`\`

A short smoke run:

\`\`\`sh
python benchmarks/probe_clustered_interval_comparison.py --groups 10 --prevalences 0.01,0.30 --icc 0.1 --outer 10 --bootstrap 10
\`\`\`

## Exploratory results

An independent in-session Python reproduction of the corrected 36-scenario design used the same scenario order and seed schedule, SciPy beta quantiles for the IID comparison intervals, and the corrected linear-interpolated cluster-bootstrap endpoints. All 36 scenarios completed in 32.95 seconds. This is an independent reproduction, not execution of the committed benchmark script; the exact-head CI remains responsible for validating the committed code and focused tests.

Ranges below are minimum and maximum empirical coverage across the 12 scenarios at each prevalence. Mean widths are averaged across those same scenarios.

| Prevalence | Method | Coverage range | Mean width |
|---:|---|---:|---:|
| 1% | Clopper-Pearson IID | 76–97% | 0.038 |
| 1% | Wilson IID | 85–96% | 0.037 |
| 1% | Jeffreys IID | 68–96% | 0.031 |
| 1% | Cluster bootstrap | 28–80% | 0.023 |
| 1% | Beta-binomial, low-ICC prior | 20–99% | 0.030 |
| 1% | Beta-binomial, broad-ICC prior | 71–99% | 0.076 |
| 5% | Clopper-Pearson IID | 63–99% | 0.072 |
| 5% | Wilson IID | 61–97% | 0.068 |
| 5% | Jeffreys IID | 61–99% | 0.065 |
| 5% | Cluster bootstrap | 67–92% | 0.078 |
| 5% | Beta-binomial, low-ICC prior | 67–99% | 0.068 |
| 5% | Beta-binomial, broad-ICC prior | 89–100% | 0.120 |
| 30% | Clopper-Pearson IID | 64–94% | 0.147 |
| 30% | Wilson IID | 64–91% | 0.140 |
| 30% | Jeffreys IID | 61–91% | 0.140 |
| 30% | Cluster bootstrap | 81–91% | 0.190 |
| 30% | Beta-binomial, low-ICC prior | 75–95% | 0.176 |
| 30% | Beta-binomial, broad-ICC prior | 83–97% | 0.213 |

Zero-positive outer-sample fractions ranged from 8–71% at 1% prevalence, 0–17% at 5%, and 0% at 30%.

The recorded independent reproduction has 100 outer repetitions per scenario, so its maximum binomial Monte Carlo standard error is 5 percentage points. The committed probe now defaults to 80 repetitions under its stricter work cap (maximum MCSE about 5.6 percentage points). These results remain exploratory and do not establish nominal coverage or real-world calibration.

## Interpretation

1. The nominally exact Clopper-Pearson interval is exact only under its IID binomial sampling assumption; it is not an exact interval under source-cluster dependence.
2. Wilson and Jeffreys intervals are also row-IID comparators, not cluster-aware methods. Their relatively narrow intervals do not repair the dependence mismatch.
3. The percentile cluster bootstrap is highly unstable in the sparse scenarios and can have severe undercoverage when outer samples contain no positives.
4. The hierarchical beta-binomial result is prior-sensitive. The broad ICC support increases coverage in these runs, but also substantially widens intervals. This is not evidence that the broad prior is universally calibrated.
5. The simulation does not select a replacement interval. It motivates larger, prior-calibrated studies and validation against a versioned adjudicated corpus.

## Limitations

Synthetic beta-binomial clusters only; no human-labelled or private corpus. The model assumes independent source clusters, correctly specified source grouping, no cross-cluster annotator dependence, and cluster sizes independent of latent prevalence. It does not cover informative cluster sizes, source-lineage graph errors, dataset shift, label noise, multiclass metrics, or evaluator policy. The Bayesian method is a coarse grid approximation with two illustrative priors; posterior prior weights and grid resolution require sensitivity analysis. The 100-outer-replicate reported coverage estimates have substantial Monte Carlo uncertainty; the capped executable default uses 80 outer replicates. No production behavior, evaluator, API, schema, dependency, workflow, provider, deployment, or release was changed.
