# SQLite concurrent readers, writers, and checkpoint pressure

Status: standalone research probe. No production behavior is changed or validated.

## Question

How does a small file-backed SQLite workload behave with concurrent readers and a committing writer under WAL versus rollback-journal (DELETE) mode, and what does a pinned WAL snapshot do to checkpoint progress?

## Reproduction

```bash
python benchmarks/prototype_sqlite_concurrent_readers_writers.py --journal-mode WAL
python benchmarks/prototype_sqlite_concurrent_readers_writers.py --journal-mode DELETE
```

Each invocation creates a fresh temporary database. Four reader threads each execute 40 aggregate reads while one writer performs 30 commits. The probe records read and writer-commit p50/p95/p99 using the median for p50 and the nearest-rank estimator (rank = ceil(p × n)) for p95/p99, checks that all writes commit, and confirms that readers return 160 samples. For n=30, p95 and p99 therefore select the 29th and 30th ordered observations; these small-sample tail estimates are coarse. WAL mode additionally pins a read snapshot, commits 12 updates on a separate connection, records WAL size and PASSIVE checkpoint state, verifies snapshot stability, then releases the reader and requires TRUNCATE to reclaim the WAL.

## Executed observations

Environment: Python 3.13.5, SQLite 3.46.1. One initial run plus two repeats per journal mode completed without lost writes, worker timeout, or sample-count mismatch.

| Mode / run | Reader p50 ms | Reader p95 ms | Reader p99 ms | Writer p50 ms | Writer p95 ms | Writer p99 ms |
|---|---:|---:|---:|---:|---:|---:|
| WAL A | 0.5294 | 2.2818 | 7.0304 | 0.6386 | 1.2458 | 1.7658 |
| WAL B | 0.5821 | 3.0439 | 4.6348 | 0.5533 | 1.6707 | 5.3272 |
| WAL C | 0.6238 | 3.5713 | 5.1113 | 0.8435 | 4.0567 | 4.9305 |
| DELETE A | 0.4984 | 5.2717 | 59.2567 | 1.4997 | 7.7381 | 9.5610 |
| DELETE B | 0.3868 | 3.3248 | 54.3493 | 1.3097 | 3.4171 | 5.2384 |
| DELETE C | 0.3622 | 4.7367 | 54.2864 | 1.7097 | 3.0477 | 6.9504 |

WAL pinned-reader observation: 49,472 WAL bytes before PASSIVE; PASSIVE returned `(busy=0, log_frames=12, checkpointed_frames=0)` in this run. The read transaction continued to observe its pinned counter value while the writer committed. After reader rollback/close, TRUNCATE returned `(0, 0, 0)` and the WAL file measured zero bytes.

## Interpretation

- All 3 runs in both modes committed exactly 30 writes and produced all 160 reader samples.
- In these short runs, DELETE mode showed markedly higher reader p99 (about 54–59 ms) and higher writer p95/p99 than WAL. Treat this only as a contention signal in this synthetic workload, not as a general mode ranking.
- WAL allows the writer to commit while the old reader snapshot remains stable; the pinned reader prevented the PASSIVE checkpoint from advancing in this fixture. Releasing it allowed TRUNCATE to reclaim the WAL.
- Timing is noisy and sample sizes are small. Do not compare these figures with the earlier six-store microbenchmark as if they shared a workload; do not infer a production SLO, concurrency ceiling, WAL growth rate, or reason to change journal-mode defaults.

## Evidence boundary and next experiment

This probe does not model production SQL joins, workspace/principal/authorship predicates, ReasoningEngine orchestration, API request mix, multiple processes, disk saturation, checkpoint autocheckpoint policy, busy retries, or long-lived transaction distributions. It does not validate the production shared-session implementation.

Next useful research step is a parameterized soak test with configurable reader count, writer batch size, transaction hold duration, page size, and checkpoint policy, plus multiple independent processes and explicit busy/locked error accounting. Keep WAL and DELETE results separate.


## Probe robustness follow-up

The startup barrier now has a bounded wait and is aborted by any worker that fails before or during synchronization. Worker threads are daemonized as a final process-exit safeguard; the coordinator still joins each worker and fails the run if any remain alive. A deterministic injected reader-connection failure verifies that the barrier releases all peers rather than leaving the process stuck.

Tail percentiles p95/p99 use the documented nearest-rank estimator, not floor((n-1) × p); p50 remains the conventional median. This changes the small-sample p95/p99 selection explicitly and avoids silently understating the upper tail. These methodological corrections do not alter the historical timing table above; those values are retained as the original run record and should not be reinterpreted as recomputed estimates.


## Fault-order regression follow-up

The reader-startup fault test now checks not only that the injected setup error is reported and all worker threads exit, but also that the initiating `OSError` is the first diagnostic before any peer `BrokenBarrierError`. This is the observable contract for the worker's record-under-lock-then-abort ordering. It is a deterministic regression assertion for the research harness only; it does not imply a production SQLite adapter or Reasoning Engine guarantee.

Validation status for this follow-up: source/test change only. The updated pytest, Ruff, and GitHub Actions results have not yet been executed on this exact branch HEAD; do not treat the inherited PR #825 timings or prior source inspection as validation of this new assertion.
