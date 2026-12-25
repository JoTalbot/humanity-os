# Research: citation-lineage validator scaling envelope

Status: synthetic benchmark and acceptance probe only. No production capacity claim.

## Question

The citation source-family lineage validator accepts bounded artifact registries and resolves each artifact to a canonical root. Before any adoption, characterize how its graph traversal behaves as the artifact count grows and when many artifacts share ancestors.

## Method

`benchmarks/probe_citation_lineage_scale.py` builds two valid in-memory graph shapes:

- **star**: every derived artifact points directly to one canonical root;
- **shared-parent DAG**: each derived artifact points to the canonical root and the preceding derived artifact, exercising repeated shared-ancestor lookups while retaining a shallow graph.

For each size, the probe reports median validator wall time and maximum `tracemalloc` peak across repeated validator calls. Defaults cover 100, 1,000, 5,000, and 10,000 artifacts, three repeats, and both graph shapes. The test module covers small deterministic cases and enforces the validator's artifact-count bound.

Run:

```sh
python benchmarks/probe_citation_lineage_scale.py
pytest -q tests/test_citation_lineage_scale.py
```

## Interpretation rules

- The benchmark isolates in-memory validation. It excludes JSON decoding, filesystem reads, network, database access, concurrent callers, and real corpus distributions.
- `tracemalloc` reports Python-tracked allocations, not process RSS, allocator fragmentation, native memory, or container/cgroup usage.
- Wall time is a local microbenchmark, not an SLO or throughput guarantee.
- The shared-parent DAG is deliberately shallow. It does not test maximum-depth chains or adversarial recursion limits.
- Results must be recorded with Python version, platform, exact commit, sizes, shapes, and repeat count before being compared across environments.

## Acceptance boundary

The validator's configured artifact ceiling is 20,000 and its lineage resolver has a depth guard of 256. Those are input-policy limits, not evidence that a 20,000-node graph meets a latency or memory target. Any production adoption still requires representative, privacy-approved corpora, process-level memory measurement, concurrency tests, and an explicit operational budget. No production citation flow should infer source independence from benchmark results.
