# SQLite online backup under concurrent WAL writer churn

## Question

When a Python sqlite3.Connection.backup() operation copies a live WAL-mode
database in small page batches, what does its progress callback reveal if
another connection commits writes during the copy? In particular, can a
backup restart work without corrupting the destination?

## Method

The standard-library-only probe
benchmarks/probe_sqlite_online_backup_writer_churn.py creates a temporary
WAL database, seeds 5,000 rows, and copies it with pages=1. By default, a
second connection commits three small transactions at deterministic progress
callback intervals; --writer-connection same instead writes through the
source connection being backed up. The probe records each callback's remaining and total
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

## API semantics confirmed against upstream documentation

SQLite documents that a write to the source through another connection (or
an external process) can cause the next backup step to restart the copy.
The same-handle write case is a distinct optimization: for a file-backed
source, SQLite updates the destination along with the source rather than
restarting the entire operation. The default five-run probe uses a second connection,
so it exercises the restart-prone case. The optional same-handle mode lets
the experiment contrast that path with SQLite's in-place source/destination
update optimization.

SQLite explicitly warns that sufficiently frequent restarts can prevent a
backup from ever completing. Therefore a successful backup gives a
consistent, up-to-date snapshot, but the API does not provide a finite
completion-time guarantee under unbounded source writes.

The progress values are snapshots from the most recent backup step. The
SQLite C API documentation states that pagecount/remaining are updated by
backup_step(), not by continuously inspecting the live source. Python's
sqlite3 wrapper exposes these values to its callback as
(status, remaining, total), and its sleep parameter controls retry delay when
the database is busy or locked.

## Same-handle versus second-connection spot check

A second controlled experiment ran five repetitions for each combination of
writer handle (same or separate) and page batch size (1, 8, or 32), with
5,000 seed rows and one attempted writer commit. On the available runtime:

| Pages per step | Writer handle | Callbacks | Commits | Backup rows | Integrity |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | same | 18 | 1 | 5,001 | ok |
| 1 | separate | 19 | 1 | 5,001 | ok |
| 8 | same | 3 | 1 | 5,001 | ok |
| 8 | separate | 4 | 1 | 5,001 | ok |
| 32 | same | 1 | 0 | 5,000 | ok |
| 32 | separate | 1 | 0 | 5,000 | ok |

All five repetitions in each row produced the same counts. With one injected
write, neither mode showed an increase in remaining; the second-connection
case added one callback with an unchanged remaining count. At 32 pages, the
copy completed before the callback could inject a write. This small experiment
is consistent with the documented same-handle optimization, but does not
measure sustained churn or establish a general callback-count/performance
relationship.

## Operational implications

- Do not treat a single progress sample or a monotonic countdown as a reliable
  completion estimate while writes continue.
- A backup worker should expose elapsed time, callback samples, and writer
  activity together; a fixed page-count estimate can understate remaining work.
- If a product needs a bounded backup window, it needs an explicit writer
  coordination/admission policy or a deadline and abort/retry policy. A retry
  policy alone does not prove that repeated attempts will eventually succeed.
- Treat backup liveness separately from snapshot consistency. A valid final
  snapshot is a safety property; eventual completion under sustained writes
  requires an additional workload or scheduling assumption.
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
- The same-handle comparison is a small deterministic spot check, not a
  cross-version performance benchmark; sustained-writer non-completion was
  not stress-tested.
- No production code, backup policy, schema, or runtime defaults were changed.

## References

- [SQLite Online Backup API — locking, restarts, and possible non-completion](https://www.sqlite.org/backup.html)
- [SQLite backup_remaining()/backup_pagecount() API semantics](https://www.sqlite.org/c3ref/backup_finish.html)
- [Python sqlite3.Connection.backup() parameters and progress callback](https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.backup)
