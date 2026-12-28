# Source-lineage cluster bootstrap: empirical coverage study

**Status:** research-only synthetic simulation, not a release gate  
**Study:** `synthetic_source_lineage_cluster_bootstrap_coverage_v2`  
**Related implementation:** PR #2422, optional source-lineage cluster bootstrap in the offline citation evaluator

## Question

The evaluator's cluster-bootstrap mode requires at least ten distinct source groups. That is a defensive minimum, not evidence that a nominal 95% percentile interval has 95% coverage. This experiment compares cluster-resampling intervals with an intentionally naive IID-row bootstrap under controlled within-source dependence.

## Design

- Outcome: binary synthetic claim-label indicator. Default target prevalence is 0.30; the CLI accepts multiple prevalence values (for example 0.02, 0.05, and 0.30) to expose rare-positive behavior.
- Independent unit: source-lineage cluster, not claim row.
- Cluster prevalence: beta-distributed latent probability followed by binomial row outcomes. The beta-binomial construction controls the intraclass correlation (ICC).
- Cluster counts: 5, 10, 20, and 40. Five groups are included only as a stress diagnostic, not as an endorsement.
- ICC: 0.0, 0.1, 0.3, and 0.6.
- Cluster sizes: balanced (8 rows each) and unequal (repeating 1, 2, 4, 8, 16 rows). Size is generated independently of latent prevalence.
- Intervals: 2.5th and 97.5th percentiles from resampling either whole clusters or individual rows.
- Outputs: empirical coverage, mean interval width, and Monte Carlo standard error for coverage.
- All randomness is seeded. The script uses only the Python standard library and has a work cap.
- The default 100 × 200 replicate configuration is intentionally sized to fit the 100-million-operation work cap; larger configurations are rejected before simulation.

Run from the repository root:

```sh
python benchmarks/probe_cluster_bootstrap_coverage.py
```

A quick deterministic smoke-sized run:

```sh
python benchmarks/probe_cluster_bootstrap_coverage.py --groups 5,10 --icc 0,0.3 --prevalence 0.02,0.3 --outer-replicates 20 --bootstrap-replicates 50
```

The probe is deliberately not wired into production evaluation and does not modify the evaluator's acceptance policy.

## Interpretation rules

1. Compare empirical coverage and interval width together. A very wide interval can achieve coverage while providing little precision.
2. Compare cluster bootstrap against row bootstrap as a dependence diagnostic. Under positive ICC, IID-row resampling is expected to understate uncertainty.
3. Treat each reported coverage rate as a Monte Carlo estimate. The accompanying MCSE measures simulation error only; it is not a confidence interval for a real evaluation dataset.
4. Do not infer that ten groups are sufficient merely because one scenario appears close to 95%. Tail behavior depends on cluster count, ICC, size distribution, prevalence, and the number of bootstrap replicates.
5. If unequal cluster sizes are associated with outcome prevalence in real data, this experiment's non-informative-size assumption does not apply. A separate informative-cluster-size design is required.

## Limitations

This is a controlled beta-binomial model, not a realistic annotation process. It assumes correct source-group IDs, independent clusters, a fixed target prevalence, no label noise, no reviewer dependence across groups, and cluster size independent of latent prevalence. It does not cover source-lineage graph misspecification, dataset shift, missing-not-at-random labels, adjudication bias, or multiclass macro-F1. Rare-prevalence scenarios are now exposed as diagnostics, but this remains a binary model and does not validate rare-class behavior in real adjudicated corpora. The output cannot validate semantic entailment, calibrate a model, or establish production answer quality.

## Decision

Keep cluster bootstrap as an optional research metric with explicit group-count and work bounds. Do not describe the ten-group floor as a statistical guarantee. Before using intervals to compare evaluators, run a larger study with informative cluster sizes, skewed group distributions, multiclass/rare-class outcomes, multiple prevalence levels, and independent human-annotator clusters, then validate assumptions against a versioned adjudicated corpus.
