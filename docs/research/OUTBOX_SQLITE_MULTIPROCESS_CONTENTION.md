# SQLite Outbox multiprocess contention probe

Status: research-only, disposable SQLite schema. This probe measures concurrent writer contention and batch amortization; it is not the production Outbox store and does not authorize dispatch, replay, provider calls, or external delivery.

## Research question

How do worker count, claim batch size, journal mode, and busy timeout affect SQLite claim transaction count, writer-lock wait, fairness, and throughput when independent processes compete for the same pending queue?

## Method

`benchmarks/probe_outbox_sqlite_multiprocess_contention.py` creates a temporary database and starts independent spawned processes. Every worker owns a separate SQLite connection. Workers synchronize at a start barrier, then repeatedly:

1. Acquire `BEGIN IMMEDIATE`.
2. Select up to N oldest pending IDs from one workspace.
3. Conditionally update only still-pending rows to claimed and record the worker ID.
4. Require exact selected/updated row-count equality, then commit.
5. Exit only after an empty claim transaction.

The harness supports DELETE and WAL journal modes, configurable worker counts and batch sizes, and an explicit SQLite busy timeout. It reports durable row counts, transaction count, empty polls, busy retries, aggregate lock-wait time, wall-clock throughput, distinct claimants, and per-worker claim distribution. It runs `PRAGMA integrity_check` after all workers exit.

Example:

```sh
python benchmarks/probe_outbox_sqlite_multiprocess_contention.py \
  --operations 10000 \
  --workers 1 2 4 8 \
  --batch-sizes 1 8 32 128 \
  --journal-modes DELETE WAL
pytest -q tests/test_outbox_sqlite_multiprocess_contention.py
```

## Interpretation rules

- Compare configurations only on the same machine, filesystem, Python/SQLite build, operation count, and seed/schema. Repeat each cell at least 10 times; report median and p95, not the best run.
- Keep transaction count and lock-wait separate from throughput. Batch size can reduce transaction count while increasing lock hold duration and delaying competing workers.
- Report each worker's claimed count. A high aggregate rate with one worker doing nearly all work is not evidence of fair scheduling.
- Treat busy retries and timeout failures as first-class outcomes. Do not silently discard failed runs.
- Run both journal modes; record the effective mode returned by SQLite rather than assuming the requested mode was accepted.
- Do not select a production batch size from this disposable schema. The production decision requires parent-state/lease/capability predicates, append-only events, crash recovery, and independent-connection races in the real store.

## Parent-side startup failure handling

The harness starts spawned workers sequentially. If a later `Process.start()`
raises, earlier children are now terminated and reaped with the same bounded
TERM/KILL cleanup before the startup error is propagated. The partially
initialized result queue is closed without waiting for a feeder thread that
was never used. A focused regression simulates the second child's startup
failure and asserts that the first child is reaped while later children are
never started.

This protects the research harness from leaking children during partial
startup; it does not prove production worker supervision or process-tree
cleanup.

## Known limitations

- This probe does not model parent execution/step eligibility, lease fencing, capability revocation, append-only event writes, receiver idempotency, crash windows, or provider latency.
- It does not simulate cancellation/recovery races or a process dying mid-transaction. Those require deterministic fault injection in the eventual real-store acceptance suite.
- Per-worker claim distribution is descriptive, not a fairness guarantee. OS scheduling and process startup can influence a short run.
- `BEGIN IMMEDIATE` serializes SQLite writers. More workers can increase contention without increasing write parallelism; WAL does not permit multiple simultaneous writers.
- Benchmark output is exploratory. No absolute throughput or latency target is asserted.

## Required follow-up before production decisions

1. Re-run at least 10 repetitions per matrix cell and summarize median/p95 throughput and lock wait.
2. Add deterministic process-kill points before commit, after claim commit, and around simulated receiver acceptance; verify durable state after restart.
3. Repeat against the eventual production schema and store, including parent lifecycle, workspace scope, event ledger, claim token, and lease predicates.
4. Exercise claim-vs-cancel, claim-vs-recovery, claim-vs-complete, and stale-outcome races with independent processes.
5. Preserve the rule that any request that may have crossed the network boundary becomes `unknown`; never infer retry safety from SQLite recovery or worker lease expiry.

No production source, schema, API, dependency, workflow, provider, runtime, delivery setting, deployment, or release is changed.
