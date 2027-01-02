# Admission audit writer contention (research)

## Question

What availability cost follows from holding SQLite's writer reservation while a
full admission-ledger audit scans its rows and persists its watermark?

The generation-binding prototype recommends `BEGIN IMMEDIATE` for legitimate
ledger writes, full audits, and quota-consuming admission. This probe isolates
the lock behavior so that its availability trade-off is measurable rather than
assumed.

## Method

Run:

```sh
python -m benchmarks.probe_admission_audit_writer_contention --rows 1000 --hold-ms 100 --busy-timeout-ms 50
pytest -q tests/test_admission_audit_writer_contention.py
```

The probe creates a disposable WAL database, populates matching primary/shadow
ledger values, and starts an audit thread. The audit obtains `BEGIN IMMEDIATE`,
reads and validates the complete ledger, then signals that its writer
reservation is held. The main thread opens an independent reader and attempts
a competing writer. The competing connection installs a SQLite trace callback that signals
when `BEGIN IMMEDIATE` is about to execute. The audit starts the controlled
hold only after receiving that signal, keeping reader-sampling latency and
pre-statement Python scheduling outside the configured contention window.
The callback is a statement-boundary synchronization point, not proof that the
SQLite lock call has already blocked; the measured writer wait remains the
authoritative contention duration.

The output separates the measured full scan duration from the total writer-lock
duration. `hold_ms` is an explicit controlled delay, not simulated CPU work;
it makes timeout outcomes reproducible and allows comparing busy-timeout
policies. Repeat with multiple row counts to measure scan scaling, and vary the
hold interval to model audit work outside the SQL scan.

## Contract under test

- WAL readers can continue to read a consistent committed snapshot while the
  audit holds the writer reservation.
- A competing writer cannot acquire the writer reservation until the audit
  commits or rolls back.
- If its busy timeout expires first, the writer receives `SQLITE_BUSY` /
  `database is locked`; the failed transaction must roll back.
- If its timeout covers the remaining audit duration, the writer can proceed
  after the audit releases the lock.
- Invalid row counts and timeout/hold values are rejected before database
  creation; booleans are not accepted as integer row counts.

A trace callback marks the competing writer's `BEGIN IMMEDIATE` statement
boundary before SQLite executes it. The audit's controlled hold begins only
after this signal; writer wait is measured around the actual SQL call.

The tests assert these behavioral outcomes without relying on tight latency
thresholds. The successful-writer test checks a conservative lower bound to
confirm that the writer actually waited for the controlled lock interval.

## Findings and design implications

The transaction-bound audit contract preserves a useful availability
distinction: readers remain available in WAL mode, while all other writers
(including admission reservations) serialize behind the audit. A short busy
timeout converts that serialization into a fast, fail-closed denial; a longer
timeout converts it into request latency. Neither policy removes the lock cost.

A production design should therefore measure, on representative data and
hardware:

- full audit scan and total lock duration by ledger row count;
- writer/admission wait p50, p95, and p99;
- `SQLITE_BUSY` frequency under realistic write concurrency;
- WAL size and checkpoint behavior during and after audits;
- admission-denial duration and retry amplification;
- behavior across independent processes, not only threads.

The audit should not be moved to a separate read transaction followed by a
watermark write: that reintroduces the time-of-check/time-of-use race unless a
stable snapshot can be proven and bound to the persisted generation. Chunking
the scan across independent transactions is likewise unsafe if it can certify
a mixed generation.

## Evidence limits

This is a local, same-host SQLite WAL experiment using Python threads and a
disposable schema. It does not measure production HUMANITY OS admission paths,
representative hardware, multiprocess scheduling, network filesystems, crash
recovery, or a safe production timeout. The deliberate hold interval is a
control variable, not a prediction of audit CPU cost. Results are measurements
of the tested Python/SQLite runtime only and must not be generalized into a
production availability SLO.

The probe changes no production schema, quota code, reservation logic, restore
path, API behavior, or authorization policy.
