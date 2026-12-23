# SQLite WAL checkpoint contention probe — 2026-12-23

## Research question

How do periodic PASSIVE checkpoints behave while multiple long-lived readers hold snapshots and a writer continues committing? The earlier multiprocess probe demonstrated a single post-write checkpoint could report `busy=0` while leaving frames outstanding. This follow-up adds a concurrent checkpoint observer and measures commit latency during the overlap.

## Prototype

`benchmarks/benchmark_sqlite_wal_checkpoint_contention.py` creates an isolated temporary SQLite database, disables auto-checkpointing for experimental control, pins independent query-only reader transactions, then runs a writer and PASSIVE checkpoint observer concurrently using separate connections. It reports checkpoint samples, remaining frames, checkpoint call duration, writer commit latency percentiles, row count, and a final TRUNCATE result after readers are released.

Example:

```sh
python benchmarks/benchmark_sqlite_wal_checkpoint_contention.py \
  --readers 3 --transactions 5000 --payload-bytes 256 --poll-interval-ms 10
```

## Interpretation contract

- PASSIVE is deliberately non-blocking with respect to reader/writer completion; incomplete progress is not itself an error.
- Track `log_frames - checkpointed_frames` alongside `busy`. A zero busy field does not establish that every WAL frame was checkpointed.
- A growing WAL file under continuously overlapping readers is consistent with SQLite's documented checkpoint-starvation behavior.
- Compare writer commit latency with checkpoint observer enabled, but do not infer production impact from a synthetic local workload.
- Final TRUNCATE is attempted only after reader release; it is a cleanup/invariant check, not a recommended production policy.

## Authoritative basis

SQLite documents that readers retain a stable end mark, checkpoints stop before overwriting pages needed by active readers, and continuously overlapping readers can prevent checkpoint completion. PASSIVE does as much work as possible without waiting for readers or writers; FULL/RESTART/TRUNCATE have different blocking semantics. See the [WAL documentation](https://www.sqlite.org/wal.html), [PRAGMA documentation](https://www.sqlite.org/pragma.html), and [wal_checkpoint_v2 API](https://www.sqlite.org/c3ref/wal_checkpoint_v2.html).

## Evidence status and limits

This commit adds a research prototype and methodology only. No benchmark execution, repository test, Ruff, package build, or exact-head CI success is claimed here. The result is not HUMANITY OS store/API traffic, production SLO evidence, crash-recovery testing, or durability evidence. Do not change production WAL/autocheckpoint settings based on this probe.

## Next experiment

Run a controlled matrix with 0/1/3/8 pinned readers, several writer transaction sizes, and polling intervals. Preserve environment details and repeat each cell enough times to report distributions rather than a single timing. Add application-store operations only after identifying a safe, isolated harness and fixture contract.
