# SQLite multi-process Outbox claim contention probe

Status: research-only prototype over a disposable SQLite schema. It is not the
application's production Outbox store and does not authorize dispatch, replay,
provider calls, or external delivery.

## Question

Does the batch-claim transaction model remain complete and duplicate-free when
independent worker processes compete for the same pending queue? How do journal
mode, batch size, and worker scheduling affect transaction counts and observed
claim distribution?

## Method

`benchmarks/probe_outbox_sqlite_multiprocess_claim.py` starts independent
processes using the `spawn` context. Each process opens its own SQLite
connection and repeatedly:

1. Acquires `BEGIN IMMEDIATE`, with a bounded busy timeout and bounded
   application-level retry budget for lock-timeout errors.
2. Selects up to the configured number of oldest pending IDs.
3. Conditionally updates only still-pending IDs and checks exact row count.
4. Commits before retaining the IDs in its process-local result.

The parent verifies complete, unique claims and durable database state after
all workers exit. Process startup is inside the same cleanup guard as result
collection: if a later child fails to start, only successfully started children
are joined/terminated and the result queue is closed. A focused regression
simulates a second-child startup failure and verifies cleanup of the first. It reports per-worker claim counts, their spread, total
productive transactions, empty polls, busy retries, and maximum worker elapsed
time. WAL and DELETE journal modes are both supported.

Run from the repository root:

```sh
python benchmarks/probe_outbox_sqlite_multiprocess_claim.py --operations 1000 --workers 4 --batch-size 16 --journal-mode WAL
python benchmarks/probe_outbox_sqlite_multiprocess_claim.py --operations 1000 --workers 4 --batch-size 16 --journal-mode DELETE
pytest -q tests/test_outbox_sqlite_multiprocess_claim_probe.py
```

## Exploratory sample

A local scratch execution used 96 rows, 3 spawned workers, and batch size 8.
Both WAL and DELETE completed with 96 durable unique claims, 12 productive
transactions, 3 empty polls, and zero application-level busy retries. In each
run one worker acquired the write lock repeatedly and claimed all 96 rows while
the other two claimed none. This is direct evidence that correctness under
serialized writes does not imply fair work distribution. These tiny runs are
illustrative only; their wall-clock times are not throughput evidence.

## Interpretation

- The correctness invariant is exact-once row ownership in this disposable
  claim table: every seeded ID is durably claimed once, with no pending rows.
- `BEGIN IMMEDIATE` serializes SQLite writers. A successful run therefore
  demonstrates correctness under this probe's process interleaving, not
  parallel write throughput.
- Per-worker claim spread is a scheduling observation, not a fairness guarantee.
  A worker can claim more batches simply because it reacquires the writer lock
  sooner. No starvation bound is established.
- WAL and DELETE results must be compared on the same filesystem, SQLite build,
  worker count, operation count, and batch size. Wall-clock values are
  descriptive only and are not CI thresholds.
- Busy retry counts depend on the configured busy timeout and scheduler; zero
  retries does not mean there was no lock waiting inside SQLite.

## SQLite semantics from the upstream documentation

The observations match SQLite's documented concurrency model: multiple
connections can read concurrently, but only one write transaction can be active
at a time. `BEGIN IMMEDIATE` attempts to acquire the write transaction at the
start and can return `SQLITE_BUSY` if another writer is active. WAL allows
readers and a writer to proceed concurrently, but it does not create concurrent
writers; checkpoint progress can also be constrained by long-lived readers.
WAL's shared-memory coordination requires participating processes to run on
the same host, so it is not a network-filesystem multi-host queue.

References:
- [SQLite transaction control](https://www.sqlite.org/lang_transaction.html)
- [SQLite isolation](https://www.sqlite.org/isolation.html)
- [SQLite Write-Ahead Logging](https://www.sqlite.org/wal.html)

## Explicit limits

This prototype does not model production parent execution/step eligibility,
workspace isolation, authorization freshness, leases/fencing, cancellation,
append-only event history, crash-after-commit recovery, idempotency keys,
ambiguous provider outcomes, receiver delivery, or WAL checkpoint pressure.
A worker process exiting cleanly is not a crash-recovery test. A committed
`claimed` row has no lease expiry or recovery transition here.

Production acceptance still requires the real store and worker path, separate
processes/connections, forced termination at transaction boundaries, recovery
and fencing tests, parent-state predicates, and receiver-side idempotency /
delivery acceptance. No production source, schema, API, dependency, workflow,
provider, runtime, deployment, release, or delivery setting is changed.


## Fresh-main reconciliation

- Reconstructed this research-only change on current `main` `1076d49dfddc527372ba315ee6cea465720febd3`; the prior branch base `1318461200a1021141518a07e98362e9805fbd68` had become stale after two main commits.
- The probe, tests, and methodology are carried forward unchanged from reviewed source HEAD `916a74115f2e924cda5ae2ad0b1e4c84aabe5b74`. Agent 8 review #6511708976 found no actionable P1/P2 on that source. The reconciliation changes ancestry, not benchmark behavior.
- Exact-head CI for the reconciled branch and refreshed independent review are pending. No local repository pytest/Ruff or benchmark run is claimed in this connector-backed session.
- This remains a disposable-schema concurrency experiment, not production Outbox acceptance. T2 remains BLOCKED.
