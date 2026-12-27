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

## Checkpoint-mode interpretation

The experiment deliberately uses `TRUNCATE` with `busy_timeout=0`: it tests a fail-fast restore gate, not a general-purpose checkpoint scheduling policy. SQLite documents materially different modes:

- `PASSIVE` checkpoints as much as possible without waiting for readers or writers; it may leave frames behind and does not invoke the busy handler.
- `FULL` waits for writers to finish and for readers to advance to the latest snapshot, then checkpoints all frames. It blocks concurrent writers while pending, but readers may continue.
- `RESTART` adds a wait for readers to finish using the WAL after checkpointing.
- `TRUNCATE` has RESTART semantics and additionally truncates the WAL to zero bytes only on successful completion.

Therefore a successful PASSIVE or FULL checkpoint is not interchangeable with a successful TRUNCATE when restore publication requires the old WAL sidecar to be reset. The restore precondition should inspect the actual result tuple and verify the required completion semantics; it must not infer success merely because a checkpoint pragma returned a row. The current probe's zero-timeout TRUNCATE result is intentionally conservative and does not measure how long a production busy-handler policy should wait.

SQLite's pragma documentation defines the first result column as the busy indicator for FULL/RESTART/TRUNCATE and the other columns as total and checkpointed frames. A completed TRUNCATE returns zero log and checkpointed frames. See the official [WAL documentation](https://www.sqlite.org/wal.html), [checkpoint pragma documentation](https://www.sqlite.org/pragma.html), and [checkpoint C API documentation](https://www.sqlite.org/c3ref/wal_checkpoint_v2.html).

## Multiple-reader starvation and quiescence

The single-reader experiment establishes that one cross-process snapshot is sufficient to prevent a TRUNCATE checkpoint from completing. It does not establish that observing one reader exit is enough for a real service: every active read transaction has its own WAL end mark, and a checkpoint must stop before overwriting pages needed by any older reader. SQLite's WAL documentation explicitly warns that continuously overlapping readers can prevent checkpoints from completing and allow the WAL to grow without bound.

Operational consequence: restore quiescence must be global for the database, not scoped to one worker or one process. A coordinator should stop admission of new reads, drain or terminate all participating workers/background jobs, and then require a successful TRUNCATE result before sidecar handling or staged-database publication. A one-time busy result is evidence that the gate is not yet satisfied; repeatedly retrying while new readers are still admitted can livelock the restore sequence. This is a design implication from SQLite's documented reader/checkpoint model, not a tested HUMANITY OS shutdown implementation.

The current probe intentionally covers one reader and one writer. A follow-up experiment should use two independent reader processes with staggered release, asserting that releasing the first does not permit TRUNCATE while the second retains its snapshot. This is a recommended next validation, not a result claimed by this batch.

Source: [SQLite WAL documentation, sections 2.2 and 2.3](https://www.sqlite.org/wal.html).


## Staggered release with two independent readers

The follow-up probe `benchmarks/probe_sqlite_wal_two_reader_release.py` starts two separate Python reader processes, verifies that both hold the same pre-write snapshot, and then commits a newer generation from the writer. It attempts TRUNCATE once while both readers are active, releases only the first reader, attempts TRUNCATE again, and finally releases the second reader before the last attempt.

Run:

```sh
python benchmarks/probe_sqlite_wal_two_reader_release.py
pytest -q tests/test_sqlite_wal_two_reader_release.py
```

The contract is deliberately stronger than the one-reader probe: the first attempt must report busy; the second attempt must still report busy after the first reader exits; the WAL must remain intact while the second reader retains its snapshot; only after both processes exit may TRUNCATE return no busy result with zero remaining frames and a zero-length WAL. This directly tests the staggered-release claim rather than inferring it from SQLite documentation. It remains a deterministic local-filesystem probe, not a production shutdown test or a starvation-duration benchmark.

## Restore implications

A restore coordinator cannot assume that stopping request admission in one process closes every SQLite reader. It must account for worker processes, background tasks, CLI tools, and any other process that can retain a read transaction. A busy TRUNCATE checkpoint remains a hard stop: do not remove sidecars or publish the staged database. Retry only after the blocking reader/process has ended and the checkpoint succeeds.

The result does not define a production process registry, shutdown protocol, timeout policy, or forced-termination policy. Those require separate design and acceptance work.

## Evidence limits

This is a deterministic local-process experiment, not a performance benchmark or production restore test. It does not test cross-host/network filesystems, process crashes, power loss, directory fsync, Windows-specific handle behavior, concurrent multi-process writers, or HUMANITY OS restore integration. The result is SQLite/Python/runtime/filesystem specific and should be rerun on every supported deployment platform.
