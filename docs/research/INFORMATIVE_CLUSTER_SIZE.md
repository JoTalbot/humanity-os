# Informative source-cluster size: conditional coverage probe

**Status:** research-only synthetic simulation; not a release gate  
**Study:** `synthetic_informative_source_cluster_size_v1`  
**Motivation:** the earlier [cluster-bootstrap coverage study](CITATION_CLUSTER_BOOTSTRAP_COVERAGE.md) explicitly assumed cluster size was independent of latent prevalence and identified informative cluster size as an untested limitation.

## Research question

How do percentile source-cluster bootstrap and naive IID-row bootstrap behave when source clusters with higher or lower latent positive prevalence systematically contribute more rows?

This matters because the evaluator's row-weighted prevalence estimand can shift when cluster size is associated with source-level outcome prevalence. A bootstrap interval should be evaluated against the estimand actually being estimated, not against the unweighted mean of cluster probabilities.

## Design

- Generate independent source-level latent probabilities from a beta distribution with mean 0.30 and ICC-controlled concentration.
- Use 10, 20, and 40 source groups; ICC values 0.1, 0.3, and 0.6.
- Assign repeating cluster sizes 1, 2, 4, 8, and 16 by latent-probability rank:
  - `positive`: higher-prevalence sources receive larger cluster sizes.
  - `negative`: higher-prevalence sources receive smaller cluster sizes.
- Generate binary row outcomes with a binomial draw inside each source.
- Compare 95% percentile intervals from whole-source resampling with intervals from IID-row resampling.
- Report coverage, mean interval width, Monte Carlo standard error, and the mean shift in the finite-population row-weighted truth relative to the unweighted cluster mean.
- The coverage target for each outer replicate is its finite-population row-weighted latent prevalence:
  `sum(cluster_size * latent_probability) / sum(cluster_size)`.
  This is a conditional finite-population estimand. It avoids incorrectly scoring row-weighted intervals against the unweighted mean of cluster probabilities.
- Seed all simulation randomness and reject workloads above a 100-million sampling-work cap before starting.

## Run

From the repository root:

```sh
python benchmarks/probe_informative_cluster_size.py
```

A quick deterministic smoke-sized run:

```sh
python benchmarks/probe_informative_cluster_size.py --groups 10,20 --icc 0.3,0.6 --outer-replicates 20 --bootstrap-replicates 50
```

Default configuration: 18 scenarios, 100 outer replicates, 200 bootstrap replicates, estimated work 60,740,400 (below the 100,000,000 cap).

## Interpretation

1. A positive size-prevalence association changes the row-weighted target upward; a negative association changes it downward. This is a change in estimand, not merely a variance effect.
2. Compare coverage and interval width together. Coverage alone can reward uninformatively wide intervals.
3. Compare cluster and row bootstrap as a dependence diagnostic, not as a competition in which either method is presumed valid.
4. Treat coverage as a Monte Carlo estimate; MCSE measures simulation noise, not uncertainty in a real evaluation corpus.
5. The rank-based size assignment is deliberately extreme and synthetic. It demonstrates a failure mode; it does not estimate the prevalence or direction of informative cluster size in production data.

## Limitations and non-claims

This design assumes source identities are correct and independent, beta-binomial outcomes, a fixed number of groups, and a deterministic rank association between latent prevalence and cluster size. It does not model source-lineage graph errors, repeated annotators, missing-not-at-random labels, multiclass macro-F1, rare-class behavior, or evaluator selection effects. It does not validate semantic entailment, production citation quality, the optional evaluator's minimum-group threshold, or Outbox acceptance. No private or human-labelled corpus is read.

The earlier non-informative-size study and this conditional finite-population study answer different questions. Their coverage figures should not be pooled or compared without accounting for their different target estimands and data-generating processes.

## Literature context

The estimand distinction is established in cluster-randomized-trial methodology: participant-average and cluster-average targets can diverge when outcomes depend on cluster size, and the weighting scheme must be selected to match the intended population. This probe applies that general lesson to row-weighted source-level evaluation metrics; it does not transplant a treatment-effect estimator into the citation evaluator.

- Harhay et al., *Estimands in cluster-randomized trials: choosing analyses that answer the right question* (2023): https://pmc.ncbi.nlm.nih.gov/articles/PMC9908044/.
- Blette et al., *Evaluating Informative Cluster Size in Cluster Randomized Trials* (2026): https://pubmed.ncbi.nlm.nih.gov/42852959/.
- Huang & Leroux, *Informative Cluster Sizes for Sub-Cluster Level Covariates and Weighted Generalized Estimating Equations* (2011): https://pmc.ncbi.nlm.nih.gov/articles/PMC3137732/.

These references motivate explicit estimand definition and sensitivity analysis. They do not validate this probe's rank-based data-generating process or imply that percentile cluster bootstrap has nominal coverage under informative cluster size.
