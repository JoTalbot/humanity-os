# Research: source-lineage cluster bootstrap for citation-support metrics

## Motivation

The offline citation-support scorer reports point estimates for false-support rate,
contradiction-miss rate, macro-F1, coverage, abstention, and selective risk. Its
existing limitations correctly note that no confidence intervals or source-lineage
split are computed. Treating every claim as independent would produce misleadingly
narrow intervals when many claims reuse the same source or copied source family.

## Prototype

The optional `cluster_bootstrap()` path resamples source groups, not individual
rows. Each JSONL record may carry an opaque `source_group_id`; ordinary point
scoring remains compatible with records that omit it, but bootstrap mode requires
it on every row. All cases derived from the same source lineage must use the same
group ID, including copied or derivative documents. For multi-source cases, use a
stable cluster ID that joins cases sharing any evidence lineage (the connected
component of overlapping/derivative source families), rather than assigning one
ID per citation or per claim. IDs should be opaque and must not contain source text
or personal data.

The prototype:
- requires at least 10 distinct source groups;
- samples the same number of groups with replacement per replicate;
- retains every row belonging to each sampled group;
- uses a deterministic seed and 95% percentile intervals;
- reports valid-replicate counts and withholds an interval if fewer than 80% of
  requested replicates define that metric;
- limits the run to 100–10,000 replicates;
- caps cumulative sampled-row work at 20 million visits and rejects oversized in-memory inputs;
- fixes the macro-F1 class set to labels present in the original dataset, counting a class absent from a replicate as zero rather than silently dropping it.

Run it with:

```sh
python benchmarks/evaluate_citation_support_labels.py labels.jsonl \
  --bootstrap-replicates 2000 --bootstrap-seed 0
```

## Interpretation and limits

This is a research diagnostic, not a production verifier or a guarantee of
statistical coverage. The cluster ID is a methodological input: if copied sources
are assigned different IDs, the interval can still be overconfident. Ten clusters
are only a minimum guard, not a claim of adequate tail precision. The percentile
bootstrap does not correct annotation bias, class imbalance, domain shift, or
dependent human reviewers. It does not implement a train/test source-lineage
split, and no human-labelled corpus is included.

Intervals describe sampling variation across the supplied source groups and
agreement with adjudicated labels. They do not estimate factual truth or semantic
entailment. Provenance verification remains separate and unchanged.

## Safety boundary

Research-only. No production answer flow, citation validator, API/schema,
dependencies, provider/model calls, private corpus, ACL, memory, runtime, workflow,
deployment, or release behavior is changed.
