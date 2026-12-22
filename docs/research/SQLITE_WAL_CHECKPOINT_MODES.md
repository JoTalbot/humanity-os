# SQLite WAL checkpoint-mode behavior with a pinned reader

## Question

How do SQLite's PASSIVE, FULL, RESTART, and TRUNCATE checkpoint modes behave when an older read transaction is still active, compared with the same checkpoint attempt after readers are absent?

This complements the auto-checkpoint threshold experiment: it focuses on explicit checkpoint semantics and distinguishes the checkpoint `busy` result from whether all reported WAL frames were checkpointed.

## Method

Run:

```bash
python benchmarks/benchmark_sqlite_wal_checkpoint_modes.py
```

The dependency-free harness creates a fresh temporary file-backed database for each mode, reader state, and repeat.

- WAL mode, `synchronous=NORMAL`, and `wal_autocheckpoint=0` to prevent implicit checkpointing from obscuring the explicit attempt.
- One writer connection; an optional second connection starts a read transaction and reads the empty table before the writer begins.
- The writer commits 80 transactions of eight 4 KiB rows by default.
- Each case attempts exactly one of PASSIVE, FULL, RESTART, or TRUNCATE while the reader is either absent or still pinned.
- The probe records checkpoint duration, SQLite's `busy/log_frames/checkpointed_frames` tuple, and WAL sidecar size before and after the attempt.
- A pinned reader is checked for snapshot stability, then released; a final TRUNCATE checkpoint must complete and the expected row count must be present.
- Three fresh-database repeats are used by default. The busy timeout defaults to 100 ms so blocked modes do not stall the whole matrix.

## Reduced smoke result

A reduced one-repeat smoke matrix was executed with Python's SQLite runtime in this environment: 20 transactions × four 1 KiB rows, 50 ms busy timeout. The control cases without a pinned reader fully checkpointed all 82 reported frames for PASSIVE/FULL/RESTART; TRUNCATE had already reset the WAL and reported 0/0. With the reader pinned:

| Mode | busy | log frames | checkpointed frames | Fully checkpointed |
|---|---:|---:|---:|:---:|
| PASSIVE | 0 | 82 | 2 | no |
| FULL | 1 | 82 | 2 | no |
| RESTART | 1 | 82 | 2 | no |
| TRUNCATE | 1 | 82 | 2 | no |

After releasing the reader, the final TRUNCATE completed in every case and the expected 80 rows were present. This demonstrates why PASSIVE's `busy=0` must not be interpreted as a complete checkpoint: in this reduced fixture it copied only 2 of 82 frames. These are smoke observations, not the default three-repeat benchmark results or production performance claims.

## How to interpret the result

- Do not interpret `busy=0` alone as proof that a PASSIVE checkpoint completed: compare `checkpointed_frames` with `log_frames` as well.
- FULL, RESTART, and TRUNCATE can wait for readers/writers and may report a busy outcome when the timeout expires.
- A checkpoint that cannot advance past an old reader is not a data-loss event; the WAL remains available to readers and can be checkpointed after the snapshot is released.
- Compare WAL bytes only within the same local runtime and fixture. Filesystem allocation, page layout, and SQLite version affect byte counts.
- The final TRUNCATE is a cleanup/assertion gate after releasing the reader; it is not the mode under study.

## Evidence boundary

This is a synthetic, single-process mechanism probe with one writer and at most one reader. It is not a HUMANITY OS store workload, multi-process soak, production SLO, crash-recovery test, or durability proof. It does not justify changing production WAL, synchronous, connection-lifetime, or checkpoint defaults. Any operational proposal must first use representative store operations, realistic reader lifetimes, multiple writers, longer randomized runs, and exact-head repository validation.
