# SQLite WAL recovery and reader-pinned checkpoint probe

## Research question

What does SQLite expose after a writer process exits immediately after a WAL
commit, and can a long-lived reader prevent a truncating checkpoint from
discarding frames that remain necessary to that reader's snapshot?

This complements the process-exit and concurrent-reader probes in
`SQLITE_CHECKPOINT_PROCESS_CRASH_PROBE.md`. It does not claim OS-crash,
power-loss, or storage-device durability.

## Method

`tests/test_quota_checkpoint_wal_recovery_probe.py` uses real SQLite WAL
files and a child process that:

1. opens the database in WAL mode;
2. disables automatic checkpointing for that connection;
3. writes the sequence and cursor in one transaction;
4. commits, then exits via `os._exit` without normal connection-close cleanup.

The parent confirms that committed WAL frames remain and reopens the database.
The probe runs with `synchronous=FULL` and `synchronous=NORMAL`.

A second scenario establishes a read transaction on the old checkpoint, runs
the same committed-writer process, and verifies that the existing reader keeps
seeing its original snapshot. A separate connection requests
`PRAGMA wal_checkpoint(TRUNCATE)`. The checkpoint must report busy while the
reader is active. After the reader ends, the truncating checkpoint must
complete, and a fresh connection must observe the new checkpoint tuple.

## Local experiment

A local Python reproduction observed:

- after a committed writer exits without closing, the WAL file remains
  non-empty and reopening recovers the complete new tuple;
- a reader established before the writer commit continues to observe the old
  tuple;
- `wal_checkpoint(TRUNCATE)` reports a busy reader while that snapshot is
  active;
- after the reader releases its snapshot, truncation completes and the new
  tuple remains readable.

The repository test and CI results are authoritative for this branch; the
manual reproduction is not a substitute for them.

## Interpretation and limits

- A process exit after commit leaves WAL frames that SQLite can replay on
  reopen. This is process-crash recovery, not proof that the commit survived
  kernel failure or sudden power loss.
- A reader snapshot can pin WAL content and prevent a truncating checkpoint
  from completing. Checkpoint scheduling must therefore tolerate busy results
  and retry after readers release their snapshots.
- The checkpoint result is not a signal to discard the database or advance a
  trust anchor. The application must continue to rely on its durable local
  checkpoint tuple and external authority protocol.
- The probe does not inject corruption into WAL headers or frames, interrupt
  the checkpoint operation mid-write, emulate filesystem/device cache loss,
  or test networked filesystems and multi-host locking.
- It does not establish that `synchronous=NORMAL` is safe against power loss.
  The parent process and kernel remain alive throughout the experiment.

Research-only. No runtime persistence, quota admission, schema, API, or
deployment behavior is changed.
