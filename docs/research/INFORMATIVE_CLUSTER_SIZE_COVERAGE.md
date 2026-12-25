# Informative cluster-size sensitivity for source-lineage intervals

**Status:** research-only synthetic simulation; not a release gate.  
**Study:** `synthetic_informative_cluster_size_coverage_v1`

## Question

The existing beta-binomial coverage probe assumes source-cluster size is independent of latent prevalence. Real annotation pipelines may violate that assumption: popular or highly salient sources can produce more claims, and their labels may have a different prevalence. This probe asks whether whole-cluster resampling remains better calibrated than IID-row resampling when cluster size is informative.

## Joint model and estimand

For each independent source cluster, draw latent prevalence (p) from a beta distribution with mean (mu) and intraclass correlation (ho). Then draw cluster size (N) conditionally:

- (P(N=16 mid p)=0.5+a(p-mu))
- Otherwise (N=4), where (a) is a bounded non-negative association parameter.

Finally draw the cluster's positive count from (mathrm{Binomial}(N,p)). The reported target is the **row-weighted marginal prevalence**, not the unweighted mean cluster prevalence:

[
	heta = rac{E[Np]}{E[N]}
       = mu + 1.2a,mu(1-mu)ho.
]

This is the exact model-implied target for the specified size mechanism. The implementation rejects association values that could make a conditional size probability leave [0, 1].

## Methods and outputs

- Whole-cluster percentile bootstrap: resample independent clusters and retain each sampled cluster's complete positive/row counts.
- IID-row percentile bootstrap: resample rows independently from the observed pooled prevalence; this deliberately ignores within-source dependence.
- Report empirical 95% coverage, mean interval width, Monte Carlo standard error, and the fraction of outer samples containing zero positive rows.
- Default sweep: 10/20/40 groups and ICC 0.1/0.3/0.6 at (mu=0.30), (a=0.60), with deterministic seeds and a 100-million work cap. The default uses 100 outer × 100 bootstrap replicates after accounting for both resampling paths.

Run:

```sh
python benchmarks/probe_informative_cluster_size.py
```

Small smoke run:

```sh
python benchmarks/probe_informative_cluster_size.py --groups 10,20 --icc 0.1,0.3 --outer-replicates 20 --bootstrap-replicates 50
```

## Rare-prevalence sensitivity

An independent Python reproduction of the same joint model used ICC=0.3, 500 outer samples and 300 bootstrap replicates. Association was set to 0.5 for rare prevalence 0.05 and 0.01 so the conditional size probability remains bounded over the full latent-prevalence support.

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

Cluster-coverage Monte Carlo standard errors ranged from approximately 1.2 to 2.2 percentage points. This is an independent exploratory reproduction, not execution of the committed probe. At 1% prevalence, neither bootstrap approaches nominal 95% coverage in the studied settings, even with 40 independent clusters. The zero-positive fraction exposes the sparse-event limitation directly. No replacement estimator is recommended by this experiment; rare-event-aware intervals and hierarchical models require a separate study.

## Work-budget accounting

The work cap counts the maximum cluster size (16) rather than its expected value. For each outer replicate and each group G, the bound includes:

- 16G row draws to generate the original clusters;
- 17G per whole-cluster bootstrap replicate (G cluster-index draws plus at most 16G row visits to calculate the resampled prevalence);
- 16G per IID-row bootstrap replicate (at most 16G row draws).

Therefore the per-group bound is 16 + 33 * bootstrap_replicates, multiplied by the sum of requested group counts, number of ICC scenarios, and outer replicates. The earlier estimate omitted the IID-row resampling path and understated work. Under the corrected formula, the old 100 × 200 defaults would estimate 138,936,000 operations and exceed the 100M cap. The default bootstrap count is now 100, yielding 69,636,000; the 100 × 200 configuration is explicitly regression-tested as over-cap.

## Interpretation and limits

Coverage and interval width must be considered together. The IID-row method is expected to be overconfident under positive ICC; the cluster method is not guaranteed to attain nominal coverage with few groups or skewed sizes. The estimand is explicitly row-weighted, so this study does not silently conflate the average source with the average claim.

The design is still synthetic. It assumes correctly identified independent source groups, a beta-binomial latent prevalence model, only two cluster sizes, a simple monotone size-association mechanism, and no cross-source annotator dependence or dataset shift. It does not validate source-lineage construction, semantic entailment, real human labels, production evaluator behavior, or any Outbox acceptance gate. Validate assumptions against a versioned adjudicated corpus before using intervals for evaluator comparisons.
