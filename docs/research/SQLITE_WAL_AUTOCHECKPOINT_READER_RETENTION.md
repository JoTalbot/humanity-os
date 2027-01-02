# SQLite WAL auto-checkpoint under a pinned reader

## Question

Does a low `wal_autocheckpoint` page threshold bound WAL file growth when an older read transaction remains open?

## Method

The standard-library probe creates a WAL database, sets `wal_autocheckpoint=10`, and commits six batches of 20 rows containing 3,500-byte values. It samples the WAL file size immediately after each commit. One case holds a read transaction whose snapshot predates the writes; the control case has no pinned reader. Both cases finish with the reader released (if present) and a TRUNCATE checkpoint.

Run:

```sh
python benchmarks/probe_sqlite_wal_autocheckpoint_reader_retention.py
pytest -q tests/test_sqlite_wal_autocheckpoint_reader_retention.py
```

The tests assert growth/reuse relationships rather than exact sizes, frame counts, or timings.

## Observation

On the local Python sqlite3 / SQLite 3.46.1 Linux runtime:

| Case | WAL bytes after commits 1–6 |
| --- | --- |
| Pinned reader | 98,912; 189,552; 280,192; 370,832; 461,472; 552,112 |
| No pinned reader | 98,912; 98,912; 98,912; 98,912; 98,912; 98,912 |

The low auto-checkpoint threshold did not bound file growth while the old snapshot was pinned. Without the reader, SQLite reused the WAL file after the first automatic checkpoint. After releasing the reader, an explicit TRUNCATE checkpoint reduced the WAL file to zero bytes in this run.

## Interpretation

- `wal_autocheckpoint` is a checkpoint trigger, not a hard WAL-size cap.
- A long-lived read snapshot can prevent checkpoint progress past frames still needed by that reader; subsequent writer commits can continue growing the WAL.
- A stable WAL file size in the control case reflects checkpoint/reuse, not necessarily truncation.
- Monitor WAL bytes and checkpoint progress together. Alerting solely on the configured auto-checkpoint threshold can miss reader-pinned growth.
- Application-level read-transaction lifetime is an operational control point. Any mitigation should bound reader lifetime without unexpectedly invalidating application work.

## Limits

This is a deterministic local mechanism probe, not a production throughput or latency benchmark. It does not establish a safe WAL-size threshold, production impact, filesystem portability, or a recommended reader timeout. Exact file sizes depend on SQLite version, page size, payload shape, and VFS. No runtime defaults or production checkpoint policy are changed.
