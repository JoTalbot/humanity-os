# SQLite WAL checkpoint starvation probe

## Question

What happens when a long-lived SQLite read transaction pins an old WAL
snapshot while another connection continues to commit writes?

## Method

Run:

```bash
python benchmarks/probe_sqlite_wal_checkpoint_starvation.py
```

The standard-library-only harness creates a temporary database in WAL mode,
disables automatic checkpoints for deterministic observation, opens a reader
transaction and establishes its snapshot, then commits 40 batches of 100 rows
from a separate writer connection. It compares:

1. a reader that remains open through a `PASSIVE` checkpoint; and
2. the same reader released before the `PASSIVE` checkpoint.

Both cases then issue `TRUNCATE` after the reader has been released. The
harness reports WAL bytes, checkpoint frame counts, row counts, and writer
batch latency. Defaults can be changed with `--batches` and
`--rows-per-batch`.

## Observed result

One local run with SQLite 3.46.1, 40 batches, and 100 rows per batch produced:

| Metric | Reader pinned | Reader released before checkpoint |
| --- | ---: | ---: |
| Rows committed | 4,000 | 4,000 |
| WAL bytes before PASSIVE checkpoint | 2,546,192 | 2,546,192 |
| PASSIVE checkpointed frames | 2 of 618 | 618 of 618 |
| PASSIVE checkpoint busy flag | 0 | 0 |
| WAL bytes after final TRUNCATE | 0 | 0 |

The important signal is the frame count, not only the busy flag: a PASSIVE
checkpoint can report `busy=0` while checkpointing only a small prefix because
an older reader still needs the remaining WAL frames. Once that reader exits,
the remaining frames can be checkpointed and the WAL truncated.

The release-before-checkpoint case had lower writer p50 latency in this single
small run, but the measurement is too small and environment-sensitive to
support a throughput claim. The harness is intended to demonstrate checkpoint
progress, not to benchmark absolute performance.

## Engineering implications

- Keep read transactions bounded; do not hold a SQLite cursor/transaction open
  across user think-time, network I/O, or an unbounded streaming response.
- For multi-page reads that need a stable result set, materialize a bounded
  snapshot or use an explicit snapshot/version design rather than retaining a
  database read transaction for the entire client interaction.
- Monitor WAL size and checkpoint progress together. A zero busy flag alone
  does not prove that all frames were checkpointed.
- If a checkpoint is incomplete, report it as deferred progress rather than
  treating it as a hard database failure. Retry after old readers have ended,
  subject to a bounded maintenance policy.

## Limits

This is an isolated reproduction, not an audit of HUMANITY OS's production
connection lifecycle. It does not model multiple processes, filesystem
latency, large payload distributions, power-loss behavior, or the application's
actual transaction pool. No production setting is changed and no tuning value
is recommended. Re-run on supported deployment platforms and against the real
connection lifecycle before adopting operational thresholds.
