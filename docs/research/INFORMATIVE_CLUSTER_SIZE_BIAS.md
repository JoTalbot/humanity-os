# Informative cluster-size weighting diagnostics (research note)

## Question

Cluster bootstrap methods account for dependence by resampling source groups. A separate issue arises when source-group size is associated with the group's outcome rate: the observation-weighted rate and the equally weighted mean of group rates then target different quantities.

This note isolates that estimand distinction. It does not claim that either estimand is universally correct; the choice depends on whether the target population is observations or source groups.

## Measures

For cluster (i), let (n_i) be its observation count and (r_i=y_i/n_i) its observed rate.

- **Observation-weighted rate**: (sum_i y_i / sum_i n_i). This gives each observation equal weight.
- **Equal-cluster rate**: (sum_i r_i / K). This gives each source group equal weight.
- **Estimand gap**: observation-weighted rate minus equal-cluster rate.
- **Size-rate covariance/correlation**: descriptive association between observed group size and observed group rate.

A positive association tends to pull the observation-weighted estimate above the equal-cluster estimate; a negative association tends to pull it below. With population covariance across the observed clusters, the identity is `observation_weighted_rate - equal_cluster_rate = Cov(n_i, r_i) / mean(n_i)`. With equal group sizes, the two rate summaries coincide.

## Synthetic scenarios

The standalone probe includes three hand-constructed examples:

1. Equal sizes, where both estimands are 0.50.
2. Larger groups with higher rates, where observation weighting raises the pooled estimate.
3. Larger groups with lower rates, where observation weighting lowers the pooled estimate.

The examples are deliberately transparent rather than Monte Carlo evidence. They demonstrate the arithmetic and should not be interpreted as empirical prevalence estimates.

## Interpretation limits

- The target estimand must be chosen from the evaluation question before interpreting either rate.
- Observed size-rate association can reflect sampling noise, selection, or a real relationship; it does not establish a causal mechanism.
- The equal-cluster mean of observed rates is not automatically unbiased for a population-level group estimand, especially with small clusters.
- These descriptive summaries do not estimate variance, confidence-interval coverage, ICC, or bootstrap validity.
- The probe is synthetic-only and is not integrated into production evaluator/runtime or release gates.

## Reproduction

Run `python benchmarks/probe_informative_cluster_size_bias.py` and `pytest tests/test_informative_cluster_size_bias.py`.
