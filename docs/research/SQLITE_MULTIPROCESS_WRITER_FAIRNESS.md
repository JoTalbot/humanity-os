# SQLite writer admission across independent processes

## Research question

The existing writer-fairness probe uses threads in one process. This follow-up
asks whether independent processes contending for the same disposable SQLite
WAL database exhibit materially different writer-admission wait, retry volume,
or per-worker completion skew. It also tests that each process owns its own
connection rather than inheriting a connection across a fork.

## Reproduction

Run from the repository root:

```sh
python benchmarks/probe_sqlite_multiprocess_writer_fairness.py
python benchmarks/probe_sqlite_multiprocess_writer_fairness.py --workers 8 --transactions 200 --hold-ms 1 --seed 73
```

The probe uses Python's `spawn` multiprocessing context, one independent
connection per child, a synchronized start barrier, a disposable temporary WAL
database, and a single counter row. Each worker repeatedly attempts
`BEGIN IMMEDIATE` with zero SQLite busy timeout. It retries only
`SQLITE_BUSY` primary result codes (including extended BUSY variants), using
bounded exponential backoff with per-process jitter. Other SQLite errors fail
the worker immediately.

The JSON report contains process IDs, per-worker completed transactions and
retry counts, p50/p95/max admission wait, transaction duration, elapsed time,
Jain's completion fairness index, final counter integrity, and failures.
Admission wait ends when `BEGIN IMMEDIATE` succeeds; transaction duration is
measured separately through commit. A parent deadline bounds the whole run and
terminates workers that exceed it.

## Experimental design

For a meaningful thread/process comparison, hold constant the Python and
SQLite versions, worker count, transactions per worker, hold duration, seed,
filesystem, and machine load. Repeat multiple seeds and retain raw JSON.
Compare distributions rather than a single run:

- completion skew and Jain index describe how work was distributed;
- worker-level admission-wait p95/max describe tail contention;
- retry counts describe how often immediate writer admission failed;
- final counter and completed totals are integrity checks, not performance
  indicators.

The first useful matrix is 2, 4, and 8 processes × at least five seeds, with
both short and deliberately longer transaction holds. Avoid interpreting
process startup time as lock wait; the reported elapsed time includes startup,
whereas acquisition wait begins immediately before each `BEGIN IMMEDIATE`.

## Interpretation limits

SQLite serializes write transactions but does not promise FIFO writer admission
or starvation freedom. A finite local experiment cannot establish either
property across workloads, operating systems, filesystems, or hosts. Process
scheduling and jitter affect observed results; WAL behavior on network
filesystems is outside this probe's scope.

This is a research harness only. It uses no HUMANITY OS database, application
store, API, provider, or production retry helper. It does not justify changing
production connection settings or adding a global retry policy. Any production
proposal would additionally need caller-specific latency budgets,
cancellation semantics, idempotency/revalidation analysis, and explicit owner
approval.

## Decision

**Research only; no production change proposed.** The purpose is to close the
single-process limitation in the earlier characterization and provide a
repeatable basis for a later controlled thread-versus-process comparison.

## Initial local smoke evidence

A local smoke matrix on Python 3.13.5 / SQLite 3.46.1 used four independent
spawned processes, 100 transactions per process, a 0.25 ms hold, and seeds
17, 23, 41, 59, and 73. All five runs completed 400/400 transactions, the
final counter was 400 in every run, and no worker reported an error. The
observed Jain completion index was 1.0 for each run; total BUSY retries were
46, 47, 40, 42, and 52. The maximum per-worker admission wait observed in
each run was approximately 299, 300, 234, 285, and 280 ms.

These values validate the harness and illustrate that retry volume and tail
wait can vary while equal fixed-work completion remains perfect. They do not
show that admission was FIFO: every worker was required to complete the same
fixed transaction count, and this small local sample is not a starvation test.

