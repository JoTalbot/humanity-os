# Reasoning Engine: bounded batch-read design

**Status:** research prototype; no production code changed.  
**Owner:** agent 5.  
**Related:** T8 / PR #629; benchmark follow-up: PR #632.

## Motivation

The current traversal calls `ClaimGraphStore.list_relations` once per expanded claim. Each call opens a SQLite connection, performs a bounded incident-edge query, materializes rows, then closes the connection. The candidate-claim lookups add further per-item reads. With at most 50 selected claims this is bounded, but it multiplies connection setup and query dispatch overhead.

## Prototype

`benchmarks/benchmark_reasoning_batch_reads.py` compares two synthetic SQLite query shapes:

- reference: one connection and one incident-edge query per requested node;
- prototype: one connection with window-ranked batch queries, retaining at most the newest `cap` relations per requested node, then returning the union of relation IDs.

Both paths report **distinct relation IDs in the union of each frontier node's top-cap incident edges**. The benchmark asserts set equality before reporting timing. Query count and median elapsed time remain separate measurements.

The batch prototype reads SQLite's active `SQLITE_LIMIT_VARIABLE_NUMBER` and reserves two bind parameters for workspace and cap. It splits larger frontiers into chunks accordingly. Each chunk ranks edges independently per node; because a node belongs to exactly one chunk, chunk boundaries do not alter per-node top-cap semantics. The reported batch query count is the number of chunks, not a hard-coded one.

The benchmark deliberately uses a minimal synthetic schema to isolate round-trip shape; it is not a measurement of production Reasoning Engine throughput.

## Correctness requirements before production use

A production batch API must preserve all of the following:

1. **Workspace isolation:** constrain relation rows and both endpoint claims to the requested workspace. Do not rely on globally unique IDs as an authorization boundary.
2. **Principal visibility:** apply the same private-knowledge visibility predicate to both source and target claims as the current `list_relations` path.
3. **Incident-edge semantics:** include incoming and outgoing edges; preserve the current relation-direction semantics after retrieval.
4. **Per-node cap:** rank incident edges independently for every frontier node before union/deduplication. A global LIMIT is not equivalent.
5. **Stable ordering:** preserve `created_at DESC, id DESC` within each node and deterministic traversal order.
6. **Truncation disclosure:** retain the existing limitation whenever any node has a full 100-edge neighborhood; a batch result must not imply completeness.
7. **Bounded parameters:** chunk frontier IDs using the active SQLite host-parameter limit, reserve parameters used by fixed predicates, and merge chunk results deterministically.
8. **Snapshot consistency:** execute all chunks in one read transaction so a concurrent graph mutation cannot produce a mixed-frontier view.

## Suggested implementation sequence

- Add a private batch-read method to `ClaimGraphStore`; keep `list_relations` unchanged for existing callers.
- Add equivalence tests that compare per-node reference results with batch results across incoming/outgoing edges, duplicate shared edges, workspace boundaries, private knowledge authored by the principal vs another principal, ties in timestamps, and neighborhoods at cap-1/cap/cap+1.
- Instrument query counts in tests rather than adding timing assertions to CI.
- Benchmark sparse chains, wide stars, dense subgraphs, and mixed-degree frontiers on the production schema.
- Only then consider switching ReasoningEngine traversal to the batch method.

## Interpretation and non-goals

The timing harness can show whether reducing connection/query count is promising on a synthetic workload; it cannot justify changing authorization, traversal limits, or API defaults. No production optimization, authorization change, inference behavior, or limit increase is proposed.


## Synthetic benchmark results — 2026-12-20

The existing harness was executed locally with Python 3.13.5 and SQLite 3.46.1 on Linux x86_64. Each case used a fresh temporary database, nine repetitions per implementation, and the median elapsed time. The harness checked equality of the distinct relation-ID unions before accepting each timing.

| Frontier nodes | Relations/node | Per-node cap | Per-node median | Batched median | Queries (per-node → batch) | Unique relation IDs | Speedup |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 10 | 20 | 100 | 1.632 ms | 0.958 ms | 10 → 1 | 200 | 1.70× |
| 50 | 20 | 100 | 21.791 ms | 5.775 ms | 50 → 1 | 1,000 | 3.77× |
| 50 | 20 | 10 | 22.322 ms | 5.068 ms | 50 → 1 | 400 | 4.40× |
| 50 | 100 | 100 | 83.213 ms | 24.732 ms | 50 → 1 | 3,150 | 3.36× |
| 50 | 250 | 100 | 221.940 ms | 59.431 ms | 50 → 1 | 4,043 | 3.73× |

### Interpretation

- In this synthetic fixture the batch shape reduced SQL executions from one per frontier node to one query for these frontier sizes, and the median was lower in all five cases.
- Dense cases still cost materially more: the window function must rank incident rows for every requested node. Reducing dispatch count does not eliminate edge-processing cost.
- The per-node cap is applied before relation-ID union/deduplication. The reported unique-ID count can therefore be lower than frontier nodes × cap when edges are shared.
- These are single-process microbenchmark observations from one runtime environment, not confidence intervals, API latency, production throughput, or a guaranteed speedup. Filesystem cache, SQLite build, schema/indexes, and graph shape affect results.
- The fixture does not model production claim joins, authorship/visibility predicates, workspace isolation, or concurrent writes. It cannot establish authorization parity or snapshot consistency.

### Next acceptance gate

Before any production switch, implement a private batch method against the real claim_relations / claims / knowledge / resource_authorship schema and add differential tests against list_relations. Cover both endpoints' visibility, workspace mismatch, directed versus symmetric relation traversal, shared-edge deduplication, timestamp ties, cap-1/cap/cap+1, chunk boundaries, and one read transaction across all chunks. Keep the existing per-node implementation as the reference until those tests pass. No production behavior or limits are changed by this research batch.
