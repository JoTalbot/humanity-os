# SQLite WAL writer-contention probe

**Status:** exploratory synthetic benchmark, not a production performance claim.  
**Date:** 2026-12-23  
**Scope:** Agent 5 research; no production code, schema, API, dependency, CI workflow, or runtime behavior changed.

## Question

How does a short, serialized SQLite write transaction behave as concurrent writer count rises, and what evidence should guide any future Agent Runtime storage optimization?

## Production source observation

The current `AgentRuntimeStore` opens independent SQLite connections with a 10-second connection timeout and enables foreign keys. Startup migration and lease-recovery paths use `BEGIN IMMEDIATE`; the owned-lease transaction deliberately holds SQLite's write lock while renewing a live lease and committing a related side effect. This is a correctness boundary, not merely a throughput choice. The probe therefore measures SQLite's writer serialization under a deliberately simple WAL workload; it does not emulate the complete runtime transaction graph.

## Reproduction

Run from the repository root:

```sh
python scripts/research_sqlite_writer_contention.py --workers 1,2,4,8 --operations 120
```

The probe creates a temporary database per worker-count case, enables WAL and `synchronous=NORMAL`, gives every worker its own connection, synchronizes worker start, and performs `BEGIN IMMEDIATE` + one 256-byte insert + commit per operation. It reports throughput, p50/p95/p99/max transaction latency, lock errors, and row-count integrity. Defaults: 120 operations per worker and a 10-second busy timeout.

## Observed local results

Environment: Python 3.13.5, SQLite 3.46.1, Linux x86_64. Two independent runs were performed, each with 1, 2, 4, and 8 writer threads (120 transactions per thread).

| Writers | Transactions per run | Throughput range (tx/s) | p95 latency range (ms) | Maximum observed latency range (ms) | Lock errors |
|---:|---:|---:|---:|---:|---:|
| 1 | 120 | 1,108–1,584 | 1.35–1.72 | 2.64–5.15 | 0 |
| 2 | 240 | 1,115–1,547 | 1.46–1.63 | 106.58–131.01 | 0 |
| 4 | 480 | 1,039–1,655 | 0.89–2.02 | 231.57–332.29 | 0 |
| 8 | 960 | 854–1,374 | 1.12–2.14 | 632.74–1,035.45 | 0 |

All eight cases wrote the expected number of rows. Throughput did not scale linearly with writer count; the observed 8-writer throughput was below the best 2/4-writer samples, while maximum wait time grew sharply under contention. The two runs also varied materially, so these figures are a directional signal rather than a stable capacity estimate.

## Interpretation and limits

1. SQLite still admits one writer at a time. More worker threads increase queued contention, not write parallelism.
2. Median and p95 values hide rare long waits; max latency is the clearest warning in this small sample.
3. No `database is locked` errors occurred with a 10-second timeout. This does not prove that lock errors cannot occur under longer transactions, slower disks, process crashes, or different filesystem semantics.
4. The probe uses threads in one process, one local temporary filesystem, tiny inserts, no readers, no fsync stress, no multi-process workers, and no runtime side effects. It is not representative of production capacity.
5. No change to `AgentRuntimeStore` is justified from this experiment alone. In particular, shortening or removing `BEGIN IMMEDIATE` around lease-owned side effects could break the atomicity guarantee.

## Research recommendation

Before tuning production, add a reproducible benchmark using the real Agent Runtime schema and transaction sequence, with both thread and process workers, concurrent read traffic, configurable transaction hold time, cold/warm cache, and p50/p95/p99/max latency plus lock/busy counts. Keep correctness assertions for lease ownership and append-only events in the same run. Evaluate bounded write batching only where the transaction semantics permit it; do not batch across independently owned leases or weaken lease checks to improve a throughput chart.

## Evidence boundary

- Executed the checked-in probe's equivalent source locally twice: 8/8 cases completed, zero lock errors, exact row counts.
- The final checked-in file was then added to the research branch; no repository CI or full test suite was run for this docs/research-only change.
- No production benchmark, multi-process benchmark, application load test, or scalability guarantee is claimed.


## Probe failure semantics

The probe treats transaction loss as a failed experiment, not just another metric. Each case now reports its expected and successful transaction counts and an `ok` flag. A case fails when any SQLite write error was recorded, successful transactions differ from `workers * operations`, or the persisted row count differs from `workers * operations * batch_size`. The command prints the complete JSON report for diagnosis and exits nonzero if any case fails.

This guard was added after independent review identified that the earlier version could print missing-write evidence while still returning exit code 0. It does not change the original performance observations; it makes future reruns safer to automate.
