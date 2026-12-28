# SQLite Outbox batch-claim microbenchmark

Status: research-only microbenchmark over a disposable SQLite schema. It is not the production Outbox store and does not authorize dispatch, replay, provider calls, or external delivery.

## Question

How much local transaction overhead can be amortized by claiming several pending rows in one SQLite write transaction, and what deterministic work reduction follows from the batch size?

## Method

`benchmarks/probe_outbox_sqlite_batch_claim.py` seeds a temporary database with a fixed number of pending operations in one workspace. Each productive claim transaction:

1. Acquires `BEGIN IMMEDIATE`.
2. Selects up to `batch_size` oldest pending IDs for the requested workspace.
3. Updates exactly those still-pending rows to `claimed` and records a probe worker ID.
4. Requires the UPDATE row count to equal the selected ID count before commit.

The probe validates that every seeded operation is claimed exactly once, no pending row remains, and the productive transaction count equals `ceil(operation_count / batch_size)`. It reports elapsed wall time and operations/second as descriptive local measurements, not acceptance thresholds.

Run from the repository root:

```sh
python benchmarks/probe_outbox_sqlite_batch_claim.py --operations 1000 --batch-sizes 1 8 32 128
pytest -q tests/test_outbox_sqlite_batch_claim_probe.py
```

## Exploratory result

A single local execution in the agent's Python environment with 1,000 seeded rows produced:

| Batch size | Productive transactions | Empty polls | Observed operations/second |
| ---: | ---: | ---: | ---: |
| 1 | 1,000 | 1 | ~847 |
| 8 | 125 | 1 | ~11,570 |
| 32 | 32 | 1 | ~43,896 |
| 128 | 8 | 1 | ~113,774 |

The deterministic result is the transaction-count reduction: batch sizes 8, 32, and 128 require 8×, 31.25×, and 125× fewer productive write transactions than single-row claiming for this 1,000-row fixture. The wall-clock numbers are one noisy microbenchmark run and must not be generalized into production throughput claims.

## Interpretation and limits

- The benchmark uses one process and one SQLite connection for claims. It does not measure multi-process writer contention, fairness, starvation, busy-timeout behavior, WAL checkpoint cost, crash recovery, filesystem variance, or remote provider latency.
- The disposable schema has no parent execution/step eligibility, authorization freshness, lease fencing, append-only event ledger, cancellation, or ambiguous-delivery recovery. Those invariants remain separate required gates.
- A larger batch reduces transaction count but can increase lock hold time and delay other workers. No optimal production batch size is selected here.
- The benchmark does not prove that batch claiming is safe for a production Outbox. Production acceptance must use the real store, workspace/parent-state predicates, conditional updates, durable event snapshots, independent connections/processes, and cancellation/recovery races.

No production source, schema, API, dependency, workflow, provider, runtime, deployment, release, or delivery setting is changed.
