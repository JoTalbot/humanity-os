# SQLite WAL checkpoint progress with staggered reader snapshots

## Question

When several independent processes hold read transactions opened at different WAL end marks, does the oldest remaining snapshot constrain passive checkpoint progress, and how does that progress change as snapshots are released oldest-first?

R60's cross-process probe established one reader/one writer. This companion experiment varies the number and age of readers without changing application code. It records checkpoint frame tuples after all readers are pinned and after each oldest reader is released.

## Run

```bash
python benchmarks/probe_sqlite_wal_multi_reader.py --readers 3 --rows-per-stage 2000 --batch-size 250 --payload-bytes 128 --trials 5
```

Each trial creates a fresh temporary WAL database. The parent starts reader processes sequentially, each in its own spawned process and connection. Between reader starts, the writer commits a fixed row stage. Thus reader 0 sees the seed, reader 1 sees the seed plus one write stage, and so on. A final write stage occurs after the newest reader has pinned its snapshot.

The writer sets `PRAGMA wal_autocheckpoint=0` on its own connection so that automatic checkpoint work does not obscure the explicit checkpoint observations. The probe reports the read-back value. This is an experimental isolation setting, not a production recommendation; the setting is connection-specific.

The parent records `PRAGMA wal_checkpoint(PASSIVE)` while all readers remain pinned, then releases readers oldest-first and records a new checkpoint tuple after each release. Every observation includes the alive reader indexes, `(busy, log_frames, checkpointed_frames)`, WAL file size, and checkpoint elapsed time. The final `TRUNCATE` result and exact row count are recorded after all readers exit.

## Validity guards

- A reader signals readiness only after beginning a transaction and reading the table count.
- The parent verifies each reader's snapshot row count against the number of rows committed before that reader started.
- Reader processes wait on parent-owned release events; no child-side timeout can silently end a snapshot during the write phase.
- Before each checkpoint, the probe verifies the expected number of remaining readers is alive.
- Cleanup releases every reader and uses bounded joins/termination.
- Final row count must equal the deterministic expected total or the trial fails.

The probe intentionally does not assert a universal number of checkpointable frames. SQLite versions, page sizes, filesystem behavior, and timing can affect observations. A PASSIVE checkpoint can make partial progress; the returned frame tuple is the primary evidence, not WAL file size alone.

## Interpretation

The experiment can test whether the oldest still-pinned snapshot is the limiting reader in this controlled workload. If checkpointed frames advance after releasing the oldest reader while younger readers remain, that is evidence consistent with end-mark constraints. It does not imply that all readers block all checkpoint progress, nor does a zero `busy` field prove the checkpoint completed all frames.

Compare trials only on the same host, SQLite build, page size, and filesystem. Retain complete per-trial JSON. The checkpoint latency values are observations of this synthetic fixture, not application request latency.

## Limits and non-goals

This is a single-writer / multiple-reader synthetic model. It does not model multiple writers, real application transaction scopes, network filesystems, power loss, backup/restore, production database sizes, or service-level objectives. It does not justify changing journal mode, synchronous mode, busy timeout, auto-checkpoint, or transaction boundaries. No application behavior or database schema changes are made.

The probe has not been executed in a full repository checkout or on the target deployment filesystem in this authoring batch. CI validates repository quality, not the empirical result. Repeated full-checkout runs and independent review remain separate evidence gates.

## References

- SQLite WAL: https://www.sqlite.org/wal.html
- SQLite PRAGMA documentation, including `wal_autocheckpoint` and `wal_checkpoint`: https://www.sqlite.org/pragma.html
