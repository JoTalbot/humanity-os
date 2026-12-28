# SQLite writer-lock fairness under contention

## Question

Does SQLite's single-writer admission provide a practically fair queue when
several independent worker threads repeatedly contend for `BEGIN IMMEDIATE`,
or can a worker that just committed reacquire the writer slot ahead of workers
that have already waited? How does bounded jittered retry affect observed
distribution and tail wait time?

## Probe

Run:

```sh
python benchmarks/probe_sqlite_writer_fairness.py
python benchmarks/probe_sqlite_writer_fairness.py --workers 12 --transactions 250 --hold-ms 1
```

The standard-library-only probe creates a disposable WAL database and gives
each thread its own SQLite connection. All workers start together, repeatedly
attempt `BEGIN IMMEDIATE` with `timeout=0`, and use bounded exponential
backoff with per-worker jitter for `SQLITE_BUSY` and its extended result codes
(such as `SQLITE_BUSY_RECOVERY`), identified by the primary result-code byte.
Each successful transaction increments one counter row. The report includes
per-worker completions, retry counts, p50/p95/max writer-admission wait (measured
immediately after `BEGIN IMMEDIATE` succeeds), transaction duration (measured
from successful admission through commit), elapsed time, final counter, and
Jain's fairness index. Admission wait deliberately excludes transaction hold,
update, and commit time so lock-queue delay is not conflated with service time.

The retry classifier masks extended result codes to their primary byte;
non-BUSY errors fail immediately. This avoids treating `SQLITE_BUSY_RECOVERY`
as a permanent failure. The final counter and total completed transaction count
are integrity checks.
The admission-wait metric ends at successful `BEGIN IMMEDIATE`; transaction
duration is reported separately through commit. This separation matters because
a slow commit must not be misreported as writer-lock queue wait.

The fairness index is descriptive: it is not a pass/fail threshold and must
not be interpreted as a SQLite guarantee.

## Interpretation boundary

SQLite serializes writers but does not promise FIFO admission or starvation
freedom. A finite run in one process cannot prove fairness or starvation
freedom across processes, hosts, operating systems, or filesystem types.
Python thread scheduling, jitter, transaction duration, and machine load all
affect the observed distribution. Repeat with several worker counts, hold
durations, and seeds; preserve raw JSON output when comparing environments.

This is intentionally not a production throughput benchmark. It does not use
HUMANITY OS database paths, production store methods, request handlers,
provider calls, or application retry helpers. It does not justify adding a
global retry policy or changing connection defaults. A production decision
would require caller-specific latency budgets, cancellation behavior,
idempotency/revalidation review, process-level measurements, and an explicit
owner contract.

## Decision

**Research only; no production change proposed.** The useful result is an
operational characterization of contention and a repeatable harness for
comparing retry strategies. Do not claim a fairness defect from a low index in
one run; investigate persistent per-worker skew across repeated runs before
drawing conclusions.

## References

- SQLite [Transactions](https://www.sqlite.org/lang_transaction.html)
- SQLite [Isolation](https://sqlite.org/isolation.html)
- Python [sqlite3 transaction control](https://docs.python.org/3/library/sqlite3.html#transaction-control)
