# SQLite WAL auto-checkpoint under a pinned reader

## Question

Does SQLite's automatic WAL checkpoint threshold bound WAL growth when another connection holds an old read snapshot?

This extends the reader-contention probe in PR #1744. The earlier probe manually requested a PASSIVE checkpoint after a write burst. This experiment leaves `wal_autocheckpoint` enabled on the writer and compares an idle reader connection with a reader transaction that pins a snapshot before the writes begin.

## Reproduction

Run from the repository root:

```sh
python benchmarks/probe_sqlite_wal_autocheckpoint.py --repeats 5
python benchmarks/probe_sqlite_wal_autocheckpoint.py --repeats 3 --autocheckpoint-pages 1000
```

Each repetition creates a fresh temporary WAL database, writes 120 transactions of 20 rows with 2 KiB payloads, records peak WAL allocation, inspects the PASSIVE checkpoint tuple, releases the reader, and requires a successful TRUNCATE checkpoint plus exact row-count verification.

The probe uses only Python's standard library. It never opens the application's configured database and does not alter application or SQLite policy.

## Synthetic measurements (2026-12-23)

Local execution on SQLite 3.46.1, five repetitions per scenario, with `wal_autocheckpoint=50` pages:

| Scenario | PASSIVE tuple (busy, log, checkpointed) | Peak WAL file bytes | Rows verified |
|---|---:|---:|---:|
| Reader connection idle | (0, 47, 47) in all 5 runs | 296,672 in all 5 runs | 2,400 per run |
| Reader transaction pinned | (0, 2,697, 0) in all 5 runs | 11,111,672 in all 5 runs | 2,400 per run |

After releasing the reader, TRUNCATE returned `(0, 0, 0)` and the WAL file measured zero bytes in every run.

A second three-run check with `wal_autocheckpoint=1000` pages produced:

- Idle reader: `(0, 660, 660)`, peak WAL allocation 4,198,312 bytes.
- Pinned reader: `(0, 2,697, 0)`, peak WAL allocation 11,111,672 bytes.

All repetitions produced the same values on this runtime. The pinned reader prevented checkpoint progress in both threshold configurations. The idle-reader WAL footprint changed with the threshold, while the pinned-reader footprint did not in this workload.

## Interpretation

- `wal_autocheckpoint` is a trigger for checkpoint attempts, not a hard WAL-size cap. A reader holding an old snapshot can prevent checkpoint progress even while the writer continues committing.
- The PASSIVE tuple is the direct progress signal. WAL file length is allocation/high-water size and can remain large after frames are checkpointed; it must not be interpreted as uncheckpointed bytes by itself.
- Releasing the reader allowed a TRUNCATE checkpoint to complete in every synthetic run.
- This supports treating long-lived read-transaction duration as a WAL-capacity concern. It does not establish a safe transaction timeout, checkpoint threshold, or production storage budget.

## Evidence limits and adoption gates

- Synthetic, single-process, two-connection workload on a temporary local database; no HUMANITY OS production database or application code was exercised.
- Results depend on SQLite version, page size, payload, transaction size, filesystem, checkpoint configuration, and workload.
- No commit-latency conclusion is drawn. No production connection lifetime, WAL policy, synchronous setting, or checkpoint setting is recommended for change.
- Before production decisions, measure actual application read-transaction lifetimes and WAL/checkpoint tuples under representative concurrent reads/writes, then validate disk headroom and backup/restore behavior.
