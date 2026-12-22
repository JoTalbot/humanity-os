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

## Observed full-matrix results

Executed with Python 3.13.5 / SQLite 3.46.1 / Linux x86_64 using the committed harness logic: three fresh-database repeats, 80 transactions × eight 4 KiB rows, and a 100 ms busy timeout. Every case retained all 640 committed rows; after releasing the reader, the final TRUNCATE checkpoint completed in all cases.

| Mode | Reader | busy | log frames | checkpointed frames | p50 checkpoint ms |
|---|:---:|---:|---:|---:|---:|
| PASSIVE | absent | 0 | 882 | 882 | 14.7632 |
| PASSIVE | pinned | 0 | 882 | 2 | 2.6863 |
| FULL | absent | 0 | 882 | 882 | 8.6891 |
| FULL | pinned | 1 | 882 | 2 | 103.7073 |
| RESTART | absent | 0 | 882 | 882 | 7.7629 |
| RESTART | pinned | 1 | 882 | 2 | 104.1211 |
| TRUNCATE | absent | 0 | 0 | 0 | 10.9660 |
| TRUNCATE | pinned | 1 | 882 | 2 | 103.4027 |

The three repeats were consistent: each pinned-reader mode reported exactly 2/882 checkpointed frames; PASSIVE returned `busy=0`, while FULL/RESTART/TRUNCATE returned `busy=1` after approximately the configured busy timeout. Without a pinned reader, PASSIVE/FULL/RESTART each completed 882/882 frames; TRUNCATE reset the WAL before reporting 0/0.

The checkpoint latency figures are local observations from one host and should not be compared as production performance or generalized across SQLite/filesystem versions. The important correctness distinction is the frame count: PASSIVE may return `busy=0` even though the checkpoint is incomplete.

## How to interpret the result

- Do not interpret `busy=0` alone as proof that a PASSIVE checkpoint completed: compare `checkpointed_frames` with `log_frames` as well.
- FULL, RESTART, and TRUNCATE can wait for readers/writers and may report a busy outcome when the timeout expires.
- A checkpoint that cannot advance past an old reader is not a data-loss event; the WAL remains available to readers and can be checkpointed after the snapshot is released.
- Compare WAL bytes only within the same local runtime and fixture. Filesystem allocation, page layout, and SQLite version affect byte counts.
- The final TRUNCATE is a cleanup/assertion gate after releasing the reader; it is not the mode under study.

## Evidence boundary

This is a synthetic, single-process mechanism probe with one writer and at most one reader. It is not a HUMANITY OS store workload, multi-process soak, production SLO, crash-recovery test, or durability proof. It does not justify changing production WAL, synchronous, connection-lifetime, or checkpoint defaults. Any operational proposal must first use representative store operations, realistic reader lifetimes, multiple writers, longer randomized runs, and exact-head repository validation.
