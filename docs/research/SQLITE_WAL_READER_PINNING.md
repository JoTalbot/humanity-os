# SQLite WAL growth under a pinned reader

## Question

Can a long-lived read transaction prevent WAL checkpoint progress while other
connections continue committing writes, and what happens after the reader ends?

## Method

The standalone probe `benchmarks/probe_sqlite_wal_reader_pinning.py` creates a
temporary SQLite database, enables WAL, disables automatic checkpoints, and
opens a reader transaction that takes a stable count snapshot. A separate
writer commits bounded batches. The probe then measures WAL size, executes a
PASSIVE checkpoint while the reader remains open, verifies the reader still
sees its original snapshot, ends the reader transaction, and runs a TRUNCATE
checkpoint.

Run with:

```sh
python benchmarks/probe_sqlite_wal_reader_pinning.py
```

The probe uses only the Python standard library and a temporary directory. It
does not open or mutate a HUMANITY OS database.

## Observation (one synthetic run)

Environment: Python 3.13.5, SQLite 3.46.1, Linux x86_64. Workload: 5,000 seed
rows, 20 writer transactions of 250 rows each, 1 KiB payload per row.

- Reader snapshot remained at 5,000 rows during all writer commits.
- Final database contained 10,000 rows.
- WAL size before the PASSIVE checkpoint: 14,152,232 bytes.
- WAL size after PASSIVE checkpoint with the reader pinned: 14,152,232 bytes.
- PASSIVE checkpoint tuple: `(0, 3435, 1675)` (busy, total WAL frames, frames
  checkpointed; interpretation is SQLite's documented checkpoint result).
- After the reader committed, TRUNCATE checkpoint returned `(0, 0, 0)` and
  WAL size fell to zero.
- Writer commit latency in this run: p50 4.917 ms, p95 8.263 ms.

These are single-run synthetic observations, not a production workload
benchmark or a general performance claim. The exact committed probe has not
yet been executed in this repository environment; the measurements above came
from an equivalent standard-library harness.

## Interpretation

A reader holding an old WAL snapshot can pin checkpoint progress and retain WAL
frames even while writers successfully commit. Ending that read transaction
allows a subsequent checkpoint to reclaim the WAL in this scenario. This is
expected SQLite WAL behavior, not by itself a HUMANITY OS defect.

Operational implications worth measuring in a later production-shaped test:

1. Identify code paths that keep read transactions open across slow work,
   streaming, or user interaction.
2. Observe WAL size and checkpoint progress together; WAL size alone does not
   establish a leak or corruption.
3. Prefer bounded read transactions and avoid holding a SQLite cursor while
   performing unrelated slow operations.
4. Do not add automatic checkpoint policy changes based on this synthetic
   result alone.

## Limits

No concurrent multi-process stress, crash injection, filesystem variation,
network filesystem, production store method, API request, or application-level
reader lifetime was exercised. No data-loss or correctness defect is claimed.
