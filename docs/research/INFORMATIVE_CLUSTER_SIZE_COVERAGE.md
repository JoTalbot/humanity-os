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
- Default sweep: 10/20/40 groups and ICC 0.1/0.3/0.6 at (mu=0.30), (a=0.60), with deterministic seeds and a 100-million work cap.

Run:

```sh
python benchmarks/probe_informative_cluster_size.py
```

Small smoke run:

```sh
python benchmarks/probe_informative_cluster_size.py --groups 10,20 --icc 0.1,0.3 --outer-replicates 20 --bootstrap-replicates 50
```

## Interpretation and limits

Coverage and interval width must be considered together. The IID-row method is expected to be overconfident under positive ICC; the cluster method is not guaranteed to attain nominal coverage with few groups or skewed sizes. The estimand is explicitly row-weighted, so this study does not silently conflate the average source with the average claim.

The design is still synthetic. It assumes correctly identified independent source groups, a beta-binomial latent prevalence model, only two cluster sizes, a simple monotone size-association mechanism, and no cross-source annotator dependence or dataset shift. It does not validate source-lineage construction, semantic entailment, real human labels, production evaluator behavior, or any Outbox acceptance gate. Validate assumptions against a versioned adjudicated corpus before using intervals for evaluator comparisons.
