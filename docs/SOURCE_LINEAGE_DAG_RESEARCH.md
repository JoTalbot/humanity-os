# Source-lineage DAG bounded-cost research

**Status:** research-only microbenchmark; no production recommendation or runtime change.

## Question

The evidence-independence path resolves each source's upstream roots with a memoized recursive DFS. `KnowledgeSource.derived_from_source_ids` permits up to 100 parents; `KnowledgeCreate` caps a record at 100 sources and rejects cycles; `IndependenceQuery` caps a request at 50 records and 500 declared sources. What is the observed cost near those bounds, and is a simple iterative topological dynamic program semantically equivalent for valid topologically ordered fixtures?

## Method

Run:

```bash
python benchmarks/benchmark_source_lineage_dag.py
```

The dependency-free fixture generates four acyclic graph shapes at 100 nodes: chain, bounded-width layered, dense (every earlier node is a parent), and shared-root fan-in. It compares the current algorithmic shape (memoized recursive root-set DFS) with an iterative dynamic program. Exact per-node root-set equality is asserted before timings are accepted. The max-request scenario evaluates five dense 100-source records (500 sources total), matching the request source ceiling.

The script defaults to 300 repetitions and reports p50/p95 wall time. Values are host- and interpreter-specific microbenchmark observations, not API latency or a production load test.

## Observed results

Executed in the project analysis runtime with Python 3.13.5. 300 repetitions, one 100-source record per shape:

| Shape | Edges | Recursive p50 / p95 (ms) |
|---|---:|---:|
| Chain | 99 | 0.0253 / 0.1411 |
| Layered | 390 | 0.0559 / 0.1700 |
| Dense | 4,950 | 0.5145 / 0.7520 |
| Shared-root fan-in | 1,683 | 0.1773 / 0.3020 |

Five dense 100-source records (500 total sources) had recursive p50 2.8309 ms and p95 3.5049 ms in the same analysis runtime. The benchmark source is committed for repeatability; its timings should be regenerated on the target host before making operational decisions.

The independent iterative prototype produced identical root sets for every tested shape. This validates the fixture and algorithmic equivalence on the generated topological DAGs; it does not establish equivalence for arbitrary malformed payloads or a production replacement.

## Interpretation and limits

- At the current 500-source request ceiling, the measured root-resolution portion is small in this synthetic fixture; this does not include database reads, Pydantic parsing, report construction, or HTTP overhead.
- The dense DAG is a deliberately pessimistic shape. It has 4,950 declared edges per 100-source record and maximizes shared-root set unions.
- The current model validation already rejects cyclic derivation lineage and bounds source count/parent count. The benchmark does not justify increasing those limits.
- The iterative prototype relies on parent-before-child topological ordering, which the fixture controls. Production source lists are not guaranteed to arrive in topological order, so adopting it would require an explicit topological sort plus cycle/error handling.
- No changes are proposed to provenance semantics, workspace/principal predicates, evidence independence classification, or API limits.

## Recommendation

Keep the existing memoized implementation and current limits. Treat iterative traversal as a possible future implementation option only if profiling on representative persisted datasets shows lineage resolution is material. If revisited, first add adversarial ordering tests and benchmark the complete `EvidenceIndependenceEngine.analyze()` path with real `KnowledgeRecord` validation and database reads.

## Evidence boundary

This is a dependency-free algorithm microbenchmark and static source inspection. It is not a repository pytest/Ruff run, full application benchmark, API security test, or exact-head CI result. No production code or data model was changed.
