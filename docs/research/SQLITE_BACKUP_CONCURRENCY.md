# SQLite online-backup consistency under concurrent writes

**Status:** research-only probe; no production persistence behavior is changed.

## Question

Does SQLite's online backup API produce a transactionally coherent database
snapshot when a WAL-mode writer commits while pages are being copied, and what
writer latency does the interleaving introduce?

This isolates the backup primitive used by the store from application-level
backup verification, file permissions, destination ownership, and restore
policy. It is not a production benchmark or a durability certification.

## Model

The disposable schema contains a singleton generation watermark and a set of
rows. A legitimate writer updates every row and advances the watermark in one
`BEGIN IMMEDIATE` transaction. The invariant is:

`metadata.generation = entries.generation` for every row in a committed state.

The probe starts SQLite's `Connection.backup()` with one-page steps. Its
progress callback commits one writer transaction while the backup is active.
The resulting backup is checked with `PRAGMA integrity_check` and by comparing
the watermark with the minimum and maximum row generations. A mixed generation
is a hard failure.

## Run

```sh
python -m benchmarks.prototype_sqlite_backup_concurrency --sizes 1000 10000 --payload-bytes 512 --repeats 5
pytest -q tests/test_sqlite_backup_concurrency.py
```

Report backup p50/p95, writer-commit p50/p95, backup size, callback count, and
snapshot consistency for each corpus size. Use the same Python/SQLite build,
filesystem, payload size, and idle-machine conditions when comparing runs.

## Interpretation and limits

- A consistent result demonstrates the online-backup API's snapshot behavior
  for this WAL-mode interleaving; it does not prove application backup files
  include every required table or validate every serialized payload.
- The writer callback is deliberately synchronized with backup progress. It
  is a race-injection seam, not a realistic concurrent workload distribution.
- This probe uses one writer and one backup reader. It does not model multiple
  processes, sustained write rates, checkpoint starvation, disk-full events,
  process termination, filesystem errors, or restore while the source is live.
- SQLite may restart backup work when the source changes. The number of
  progress callbacks and elapsed time can therefore increase; this is part of
  the measured behavior, not necessarily a defect.
- The generation invariant is test instrumentation only. It is not a
  cryptographic integrity proof or an external trust anchor.

## Decision gate

Before changing production backup code, add integration tests against the real
schema and store API, verify all expected tables and serialized records,
exercise backup destination collision and sidecar protections, and test
restore/replacement with other workspace processes active. Measure writer
latency and backup duration under representative database sizes and write
rates. Do not infer production SLOs from this deterministic microbenchmark.
