# SQLite busy timeout versus retry deadline

**Status:** research-only local SQLite experiment; no production policy change.  
**Owner:** Agent 5  
**Date:** 2026-12-28

## Question

Does the monotonic deadline in `research_prototypes/sqlite_busy_admission.py`
bound the wall-clock duration of a call to
`begin_immediate_with_retry()` when the SQLite connection has its own
non-zero busy timeout? Which timeout setting is effective when both
`sqlite3.connect(timeout=...)` and `PRAGMA busy_timeout` are used?

## Method

`benchmarks/probe_sqlite_busy_timeout_deadline.py` creates a disposable
WAL-mode database, holds `BEGIN IMMEDIATE` on one connection, and measures a
contending connection. It compares:

1. A 20 ms retry deadline with a 200 ms connection timeout while the writer
   lock is held for 70 ms.
2. A 40 ms retry deadline with connection timeout zero while the lock is held
   for 120 ms.
3. A 200 ms connect timeout followed by `PRAGMA busy_timeout=0`.
4. A zero connect timeout followed by `PRAGMA busy_timeout=100`.

The probe reports observed `PRAGMA busy_timeout`, elapsed wall time, retry
attempt count, outcome, and machine-readable SQLite error identity. The tests
use independent local connections and timers; they do not use the configured
HUMANITY OS database.

## Findings / interpretation

- The retry helper's deadline is checked between calls to
  `connection.execute("BEGIN IMMEDIATE")`. It cannot interrupt an execute
  call that is already sleeping inside SQLite's busy handler.
- If the lock is released before the connection busy timeout expires, the
  first `BEGIN IMMEDIATE` may succeed after the helper's nominal deadline.
  This is a deadline overshoot, not a retry-classification error.
- Setting the connection timeout to zero makes each admission attempt return
  promptly on contention, allowing the helper's bounded backoff/deadline to
  control the retry loop. It still does not provide a hard real-time guarantee:
  scheduler delay and the duration of SQLite calls outside the busy handler
  remain outside a strict wall-clock guarantee.
- `PRAGMA busy_timeout` exposes the effective busy-handler duration in
  milliseconds and overrides the connection's prior timeout setting for that
  connection. The effective value should be inspected after connection setup,
  not inferred only from the `sqlite3.connect()` argument.
- A non-zero connection busy timeout and an outer retry deadline are separate
  waiting layers. Their composition can make the actual request budget longer
  than either value alone.

## Operational contract for callers

For a caller that needs the retry helper's deadline to meaningfully bound
writer-admission waiting:

1. Configure the SQLite connection with `timeout=0` or explicitly set
   `PRAGMA busy_timeout=0` after connection creation.
2. Verify the effective value with `PRAGMA busy_timeout` after all connection
   initialization has run.
3. Let one layer own the wait policy: either SQLite's busy handler or an
   application retry loop. Avoid unintentionally stacking both.
4. Keep the existing distinction between exact `SQLITE_BUSY` at
   `BEGIN IMMEDIATE` and `SQLITE_BUSY_SNAPSHOT`, which requires whole-
   transaction restart rather than writer-admission retry.
5. Treat the helper deadline as a bounded retry-loop budget, not a hard
   cancellation deadline for arbitrary SQLite calls.

This is a caller-configuration finding, not a recommendation to change
production connection defaults globally. Existing production stores use
`timeout=10`; changing that default without per-operation analysis could
increase visible lock errors or alter request behavior.

## Validation

Run the focused checks from the repository root:

```sh
pytest -q tests/test_sqlite_busy_timeout_deadline.py
python benchmarks/probe_sqlite_busy_timeout_deadline.py
ruff check benchmarks/probe_sqlite_busy_timeout_deadline.py tests/test_sqlite_busy_timeout_deadline.py
```

No production source, schema, dependency, SQLite pragma, or connection factory
is changed by this research batch.

## Limits

- Local process/timer measurements are subject to OS scheduling and SQLite
  build differences; the tests use wide tolerances and assert semantic
  ordering rather than a portable latency guarantee.
- The probe does not establish production lock frequency, endpoint latency,
  throughput, fairness, or a suitable global timeout.
- It does not test network filesystems, Windows, process termination, power
  loss, or production database files.
- A zero busy timeout does not make the retry loop a hard real-time system.
