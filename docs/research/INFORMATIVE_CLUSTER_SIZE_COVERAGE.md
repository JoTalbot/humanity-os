# Informative cluster-size sensitivity for source-lineage intervals

**Status:** research-only synthetic simulation; not a release gate.  
**Study:** `synthetic_informative_cluster_size_coverage_v1`

## Question

The existing beta-binomial coverage probe assumes source-cluster size is independent of latent prevalence. Real annotation pipelines may violate that assumption: popular or highly salient sources can produce more claims, and their labels may have a different prevalence. This probe asks whether whole-cluster resampling remains better calibrated than IID-row resampling when cluster size is informative.

## Joint model and estimand

For each independent source cluster, draw latent prevalence (`p`) from a beta distribution with mean (`mu`) and intraclass correlation (`rho`). Then draw cluster size (`N`) conditionally:

- `P(N=16 | p) = 0.5 + a * (p - mu)`
- Otherwise `N=4`, where `a` is a bounded non-negative association parameter.

Finally draw the cluster's positive count from `Binomial(N, p)`. The reported target is the **row-weighted marginal prevalence**, not the unweighted mean cluster prevalence:

```
theta = E[Np] / E[N]
      = mu + 1.2 * a * mu * (1 - mu) * rho
```

This is the exact model-implied target for the specified size mechanism. The implementation rejects association values that could make a conditional size probability leave [0, 1].

## Methods and outputs

- Whole-cluster percentile bootstrap: resample independent clusters and retain each sampled cluster's complete positive/row counts.
- IID-row percentile bootstrap: resample rows independently from the observed pooled prevalence; this deliberately ignores within-source dependence.
- Report empirical 95% coverage, mean interval width, Monte Carlo standard error, and the fraction of outer samples containing zero positive rows.
- Default sweep: 10/20/40 groups and ICC 0.1/0.3/0.6 at `mu=0.30`, `a=0.60`, with deterministic seeds and a 100-million work cap.

Run:

```sh
python benchmarks/probe_informative_cluster_size.py
```

Small smoke run:

```sh
python benchmarks/probe_informative_cluster_size.py --groups 10,20 --icc 0.1,0.3 --outer-replicates 20 --bootstrap-replicates 50
```

## Rare-prevalence sensitivity

A separate independent Python reproduction used the same joint model and interval definitions, with ICC=0.3, 500 outer samples, and 300 bootstrap replicates per sample. It compared the default prevalence setting with rarer events. The association parameter was reduced to 0.5 for prevalence 0.05 and 0.01 so the conditional size probability remains in [0, 1] over the full latent-prevalence support.

| Mean latent prevalence | Association | Groups | Cluster coverage | IID-row coverage | Zero-positive outer fraction |
|---:|---:|---:|---:|---:|---:|
| 0.30 | 0.60 | 10 | 85.4% | 56.6% | 0.0% |
| 0.30 | 0.60 | 20 | 90.4% | 64.6% | 0.0% |
| 0.30 | 0.60 | 40 | 92.0% | 60.2% | 0.0% |
| 0.05 | 0.50 | 10 | 68.2% | 49.2% | 12.6% |
| 0.05 | 0.50 | 20 | 76.2% | 55.8% | 2.0% |
| 0.05 | 0.50 | 40 | 85.6% | 54.2% | 0.0% |
| 0.01 | 0.50 | 10 | 35.6% | 27.8% | 64.4% |
| 0.01 | 0.50 | 20 | 54.8% | 43.0% | 44.8% |
| 0.01 | 0.50 | 40 | 66.2% | 56.0% | 17.8% |

For cluster coverage estimates, Monte Carlo standard errors ranged from approximately 1.2 to 2.2 percentage points across these scenarios. The table is an exploratory independent reproduction, **not execution of the committed benchmark script** and not a CI test result.

The result is a warning about sparse-event inference: whole-cluster resampling performs better than IID-row resampling in these scenarios, but neither approaches nominal 95% coverage at prevalence 1%, even with 40 independent clusters. A high zero-positive fraction makes the limitation visible: a percentile bootstrap cannot manufacture event information absent from the observed sample. More clusters alone may not be enough at the studied scale.

This does not establish a preferred replacement method. Rare-event-aware intervals, hierarchical models, and explicit minimum-event / minimum-cluster reporting are candidates for a separate simulation study. Do not silently suppress zero-event samples or treat a narrow interval as evidence of precision.

## Interpretation and limits

Coverage and interval width must be considered together. The IID-row method is expected to be overconfident under positive ICC; the cluster method is not guaranteed to attain nominal coverage with few groups, rare events, or skewed sizes. The estimand is explicitly row-weighted, so this study does not silently conflate the average source with the average claim.

The design is synthetic. It assumes correctly identified independent source groups, a beta-binomial latent prevalence model, only two cluster sizes, a simple monotone size-association mechanism, and no cross-source annotator dependence or dataset shift. It does not validate source-lineage construction, semantic entailment, real human labels, production evaluator behavior, or any Outbox acceptance gate. Validate assumptions against a versioned adjudicated corpus before using intervals for evaluator comparisons.
