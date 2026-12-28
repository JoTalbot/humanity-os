# Wide-object cost of raw JSON duplicate-member preflight

## Question

How do Python's recursive duplicate-member hook and a Node lexical preflight behave as flat JSON object width grows, including early and late duplicate detection?

This follows the R294 prototype's explicitly unmeasured wide-object CPU/memory dimension. It does not change parser limits or production policy.

## Method

- Generate flat objects with 100, 1,000, 10,000, and 25,000 unique keys.
- Measure all-unique keys, a duplicate immediately after the first key, and a duplicate after all unique keys.
- Keep each UTF-8 input within the prototype's 1 MiB ceiling.
- Measure Python json.loads(object_pairs_hook=...) time and tracemalloc peak.
- Measure Node scanner time, whole child-process wall time, RSS, and post-parse heap-used snapshot.
- Default to three repetitions and report p50/p95. No performance threshold is imposed.

## Run

Run the benchmark with: python benchmarks/probe_json_preflight_wide_object_cost.py

Run focused tests with: pytest -q tests/test_json_preflight_wide_object_cost.py

## Interpretation and limits

This is a synthetic scaling probe, not a production SLO. Node RSS includes runtime startup and is not incremental peak allocation. Node heap-used is a single post-parse snapshot, not peak heap usage. Python tracemalloc excludes native/interpreter allocations. Node wall time includes process startup, while Python timing is in-process; those timings are not directly comparable.

Fixtures are flat. They do not model nested/wide mixtures, escaped-key distributions, adversarial hash collisions, HTTP buffering, concurrent requests, database writes, or endpoint overhead. The 1 MiB and 128-depth values remain prototype ceilings, not approved production defaults. No capacity or denial-of-service resistance claim is made.

Use results only to decide whether a separate node-count/CPU-budget experiment is justified. Production limits still require endpoint-specific transport limits, concurrency controls, supported runtime versions, and representative workload distributions.
