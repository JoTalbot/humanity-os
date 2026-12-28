# SQLite online backup under concurrent WAL writer churn

## Question

When a Python sqlite3.Connection.backup() operation copies a live WAL-mode
database in small page batches, what does its progress callback reveal if
another connection commits writes during the copy? In particular, can a
backup restart work without corrupting the destination?

## Method

The standard-library-only probe
benchmarks/probe_sqlite_online_backup_writer_churn.py creates a temporary
WAL database, seeds 5,000 rows, and copies it with pages=1. A second
connection commits three small transactions at deterministic progress
callback intervals. The probe records each callback's remaining and total
page counts, counts increases in remaining (a restart/work-growth signal),
and validates the resulting destination with PRAGMA integrity_check
and exact inclusion of writes committed before the terminal callback. Writes
are injected only while `remaining > 0`; the terminal callback is not treated
as an opportunity to mutate the source after the copied snapshot is complete.

This is a controlled API experiment, not a production workload benchmark.
The exact callback sequence and page counts depend on SQLite version, page
size, data shape, and writer timing.

## Observation

On the available Python runtime with SQLite 3.46.1, five repeated runs each
reported:

- 5,000 seed rows and 3 committed writer transactions;
- 31 progress callbacks;
- 3 increases in the callback's remaining page count;
- 5,003 rows in both the source and completed backup;
- destination PRAGMA integrity_check = ok.

The increases in remaining show that observed backup work can grow after
concurrent commits; progress is not necessarily monotonic. The backup still
completed with an integrity-valid destination containing all writes injected
before its terminal callback. The requested writer count is an upper bound:
large page batches can finish before the probe reaches its next injection
point, in which case no write is scheduled.

## Operational implications

- Do not treat a single progress sample or a monotonic countdown as a reliable
  completion estimate while writes continue.
- A backup worker should expose elapsed time, callback samples, and writer
  activity together; a fixed page-count estimate can understate remaining work.
- If a product needs a bounded backup window, it needs an explicit writer
  coordination/admission policy or a retry/deadline policy. This probe does
  not establish a safe threshold.
- Completion should be followed by the application's normal integrity,
  manifest, and publication checks. This experiment validates only SQLite's
  destination integrity and row-count bounds.

## Limits

- One local Linux runtime and SQLite 3.46.1; no cross-version matrix.
- Small synthetic rows and a single writer connection; no large blobs,
  multiple writers, filesystem faults, process termination, or power-loss
  testing.
- Progress-page increases are an observable work-growth signal, not a formal
  count of internal restart operations.
- No production code, backup policy, schema, or runtime defaults were changed.
