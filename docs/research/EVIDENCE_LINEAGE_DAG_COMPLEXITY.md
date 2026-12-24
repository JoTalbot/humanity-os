# Evidence lineage DAG: bounded traversal cost and preflight limits

## Question

How expensive can explicit source-lineage expansion become at the current API
limits, and does the caller-provided `max_sources` bound work before records
are materialized?

## Source audit

The current contracts impose these limits:

- `KnowledgeCreate.sources`: at most 100 sources per knowledge record.
- `KnowledgeSource.derived_from_source_ids`: at most 100 parent IDs per source.
- `IndependenceQuery.knowledge_ids`: at most 50 records.
- `IndependenceQuery.max_sources`: between 1 and 500, default 500.

`EvidenceIndependenceEngine.analyze()` first calls `KnowledgeStore.get()` for
each requested record. `KnowledgeStore.get()` selects and validates the full
JSON payload into a `KnowledgeRecord`. Only after all requested records have
been loaded does the engine sum `len(record.sources)` and reject a total above
`max_sources`.

Consequently, `max_sources` is a post-fetch analysis limit, not a strict
pre-materialization admission limit. For example, five valid records with 100
sources each and `max_sources=1` can cause 500 source entries (plus the rest
of each record payload) to be loaded and validated before rejection. The
absolute request contract still bounds the request to at most 50 records and
the per-record model bounds each source list to 100; the observation is about
the semantics of the lower caller-selected limit, not unbounded input.

For accepted requests, the engine memoizes each source's root set within its
record. The resulting cost is driven by declared derivation edges and the
number of distinct lineage roots propagated through those edges. Source IDs
and lineage are intentionally record-local.

## Probe

Run:

```sh
python benchmarks/benchmark_evidence_lineage_dag.py
```

The dependency-free probe mirrors the root memoization and shared-root
clustering loops across four shapes, each at the accepted maximum of 500
sources (five records × 100 sources):

- independent roots;
- one root with wide fan-out;
- a 100-node chain declared in reverse order to exercise maximum recursion
  depth before memoization is populated;
- dense fan-in with 50 roots and 50 derived sources per record.

It reports edge visits, root memberships, cluster count, recursion depth,
median elapsed time, nearest-rank p95 (`ceil(0.95 × n)`), and median `tracemalloc` peak over 25 repeats.

## Exploratory result

On Python 3.13.5 (25 repeats per shape; p95 uses the nearest-rank definition):

| Shape | Edge visits | Root memberships | Max recursion depth | Median time | p95 time | Median traced peak |
|---|---:|---:|---:|---:|---:|---:|
| Independent | 0 | 500 | 1 | 1.356 ms | 6.551 ms | 81,768 B |
| Wide fan-out | 495 | 500 | 2 | 1.678 ms | 2.295 ms | 65,304 B |
| 100-node chain | 495 | 500 | 100 | 2.158 ms | 2.724 ms | 66,744 B |
| Dense fan-in | 12,500 | 12,750 | 2 | 18.797 ms | 22.311 ms | 377,408 B |

The previous script used `int(0.95 * (n - 1))`, which selected the 23rd sorted observation for 25 samples rather than nearest-rank p95 (the 24th). The corrected statistic materially changes the independent-shape tail estimate; the old p95 values should be disregarded.

These values are exploratory local measurements. They do not include Pydantic
validation, SQLite reads, HTTP handling, full record payloads, or concurrent
requests. `tracemalloc` is not process RSS and excludes native allocations.

## Interpretation

- Memoization avoids repeatedly expanding the same source node's lineage.
- Dense fan-in produces the largest root-set propagation work in these bounded
  fixtures, but the measured equivalent remains modest at 500 sources.
- The 100-node chain remains below Python's normal recursion limit; this is
  evidence only for the present per-record cap of 100, not a general guarantee
  if that cap is raised.
- A small `max_sources` value does not currently prevent record fetch and
  validation work before rejection.

## Follow-up considerations

If stricter admission semantics are needed, investigate a scoped source-count
preflight that preserves the exact workspace and private-record authorization
predicate and uses a consistent SQLite read snapshot. A separate unscoped count
query would risk becoming an authorization side channel or creating a
time-of-check/time-of-use mismatch. Do not weaken existing access checks or
silently change API behavior based on this synthetic probe.

## Evidence boundary

This is a source audit plus a standard-library equivalent algorithm benchmark.
It is not an end-to-end production benchmark, a confirmed user-facing defect,
or a recommendation to change production limits. No production runtime,
schema, API, tests, dependencies, auth/ACL policy, or CI workflows are changed.
