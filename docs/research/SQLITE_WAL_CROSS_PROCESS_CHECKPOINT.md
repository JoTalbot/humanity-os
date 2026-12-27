# SQLite WAL checkpoint blocking across processes

## Research question

Does a reader in a separate process block `wal_checkpoint(TRUNCATE)` during restore quiescence, and can the writer safely retry after that reader exits?

## Method

The disposable probe creates a WAL-mode database with auto-checkpoint disabled and two committed seed generations. It starts a fresh Python interpreter that opens its own SQLite connection, begins a read transaction, reads the current marker, and holds that snapshot until the parent releases it. The parent process then commits a newer marker and attempts `PRAGMA wal_checkpoint(TRUNCATE)` with a zero busy timeout.

The child writes its PID and observed snapshot to a temporary ready file before waiting. The parent verifies that the child PID differs from its own, records WAL size before and after the blocked checkpoint, and independently reads the writer's committed value. After the child exits, the parent retries the truncate checkpoint and verifies the returned frame counts and zero-length WAL.

Run:

```sh
python benchmarks/probe_sqlite_wal_cross_process_checkpoint.py
pytest -q tests/test_sqlite_wal_cross_process_checkpoint.py
```

The probe is isolated in a temporary directory. It does not call HUMANITY OS restore code and never removes a live database sidecar.

## Expected contract

A successful run demonstrates all of the following on the tested local runtime:

- The independent reader retains the earlier `seed-2` snapshot while the writer commits `new-generation`.
- The first TRUNCATE checkpoint reports busy (`1`) and fewer checkpointed frames than total log frames.
- The WAL remains present and is not shortened while the old reader is alive.
- A new connection sees the writer's committed `new-generation` value.
- After the child reader exits, retry reports no busy result, zero remaining log frames, zero checkpointed frames after truncation, and a zero-length WAL.

This extends the prior same-process reader test to SQLite's documented cross-process locking path. It is not a claim about remote/network filesystems; SQLite WAL requires participating processes to share host-local memory.

## Restore implications

A restore coordinator cannot assume that stopping request admission in one process closes every SQLite reader. It must account for worker processes, background tasks, CLI tools, and any other process that can retain a read transaction. A busy TRUNCATE checkpoint remains a hard stop: do not remove sidecars or publish the staged database. Retry only after the blocking reader/process has ended and the checkpoint succeeds.

The result does not define a production process registry, shutdown protocol, timeout policy, or forced-termination policy. Those require separate design and acceptance work.

## Evidence limits

This is a deterministic local-process experiment, not a performance benchmark or production restore test. It does not test cross-host/network filesystems, process crashes, power loss, directory fsync, Windows-specific handle behavior, concurrent multi-process writers, or HUMANITY OS restore integration. The result is SQLite/Python/runtime/filesystem specific and should be rerun on every supported deployment platform.

SQLite references:
- https://www.sqlite.org/wal.html
- https://www.sqlite.org/pragma.html
