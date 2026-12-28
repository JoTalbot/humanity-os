# SQLite WAL checkpoint progress with staggered reader snapshots

## Research question

When independent processes hold read transactions opened at different WAL end
marks, does releasing the oldest snapshot permit additional PASSIVE checkpoint
progress while younger readers remain active?

This probe implements the experiment specified here without touching
application code or the configured workspace database.

## Reproduction

Run from the repository root:

```sh
python benchmarks/probe_sqlite_wal_staggered_readers.py --readers 3 --rows-per-stage 2000 --payload-bytes 128
pytest -q tests/test_sqlite_wal_staggered_readers.py
```

Each run creates a fresh temporary WAL database. The parent starts independent
reader processes sequentially. Each reader begins a transaction, reads the row
count to pin its snapshot, and waits for an explicit release file. Between
reader starts, the writer commits another deterministic row stage. The reader
snapshot counts therefore identify progressively newer WAL end marks.

The writer disables automatic checkpointing only on its own connection and
reads the setting back. It records a PASSIVE checkpoint tuple while every
reader is pinned, then releases readers oldest-first and records another tuple
after each release while at least one reader remains pinned. The final reader
release is followed by a separate TRUNCATE checkpoint, since SQLite may reset
the WAL and zero the frame counters once no reader remains. Each sample includes the remaining reader indexes,
`(busy, log_frames, checkpointed_frames)`, WAL bytes, and elapsed time. The
final TRUNCATE checkpoint and exact row count are checked after all readers exit.

## Validity and invariants

- Reader readiness is written only after its transaction has read the row count.
- Snapshot row counts must match the exact number of rows committed before that
  reader started.
- Every reader is a distinct child process; each remains alive until the parent
  explicitly releases it.
- The expected reader set is checked by process lifecycle before each sample.
- Checkpointed frame counts must not move backwards while at least one reader
  remains pinned. The terminal all-readers-released state is reported by the
  separate TRUNCATE tuple because SQLite may reset the WAL and return zero
  frame counts after the last reader exits.
- Cleanup releases and joins every child, with bounded termination as fallback.
- The final row count must equal the deterministic expected count; TRUNCATE
  must report no busy condition and leave a zero-byte WAL.

The probe does not assert a particular checkpoint frame count or that each
release must advance it. SQLite build, page layout, filesystem, and WAL reuse
can affect the exact tuple. Interpret the tuple rather than WAL bytes alone:
`busy=0` does not mean all frames were checkpointed.

## Interpretation limits

This is a controlled single-writer/multiple-reader experiment, not a production
load benchmark. It does not model application request scopes, multiple writers,
network filesystems, backup/restore, OS crash, power loss, or storage caches.
Elapsed times and WAL sizes are descriptive only. Do not infer an SLO, capacity
limit, universal frame bound, or reason to change journal mode, synchronous
mode, busy timeout, auto-checkpoint policy, or transaction boundaries.

The experiment is not yet evidence from the target deployment filesystem.
Repeat trials on the same host, SQLite build, page size, and filesystem before
comparing results. Automated tests validate the harness contract, not production
checkpoint behavior.

## References

- SQLite WAL: https://www.sqlite.org/wal.html
- SQLite PRAGMA documentation: https://www.sqlite.org/pragma.html
