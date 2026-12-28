# Cluster bootstrap influence diagnostics (research note)

## Motivation

A cluster bootstrap can be the correct resampling unit and still be unstable when a
small number of clusters dominate the observation count. Reporting only the nominal
number of clusters hides this concentration. This probe adds inexpensive diagnostics
that should accompany, not replace, cluster-level resampling.

## Measures

For cluster sizes `n_i`, total observations `N`, and pooled success rate
`p = sum(y_i) / N`:

- **Kish effective cluster count**: `1 / sum((n_i / N)^2)`. It equals the
  nominal cluster count for equal-sized clusters and approaches one when a single
  cluster dominates.
- **Largest cluster weight**: `max(n_i / N)`.
- **Leave-one-cluster-out shift**: maximum absolute change in the pooled estimate
  after removing one cluster.

The implementation reports warning flags when effective cluster count is below 10
or the largest cluster contributes more than 20% of observations. These are
screening thresholds for investigation, not inferential guarantees or automatic
rejection criteria.

## Synthetic example

Ten equally sized clusters of ten observations have effective cluster count 10 and
largest-cluster weight 0.10. In a deliberately imbalanced example with nine clusters
of two observations and one cluster of 1,000 observations, the nominal cluster count
is still 10 but the effective cluster count is approximately 1.04 and the dominant
cluster weight is approximately 0.982. Removing that large cluster changes the
pooled rate substantially. A nominal cluster count alone would conceal this.

## Interpretation and limits

- The Kish quantity measures concentration of cluster weights; it is **not** an
  ICC-adjusted effective sample size and does not estimate variance.
- Leave-one-cluster-out shift is an influence diagnostic, not a confidence interval,
  p-value, or proof that the influential cluster is erroneous.
- The pooled estimate weights observations. It answers a different question from
  an equally weighted mean of cluster-level rates.
- The thresholds are heuristics and must be calibrated against the target estimand,
  number of clusters, within-cluster dependence, and data-generating process.
- All examples are synthetic. No private, human-labelled, or production corpus is
  used. The probe makes no provider/model calls and is not integrated into runtime
  scoring or release gates.

## Reproduction

Run `python benchmarks/probe_cluster_influence_diagnostics.py` and the focused
test `pytest tests/test_cluster_influence_diagnostics.py`.
