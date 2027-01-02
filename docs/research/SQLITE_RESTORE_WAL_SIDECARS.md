# SQLite restore publication and stale WAL sidecars

## Research question

Can replacing a SQLite database file atomically publish a restored snapshot if the old database still has live `-wal` / `-shm` sidecars?

## Finding

No. The disposable probe creates an old database with an uncheckpointed WAL, creates and validates a separate staged database, then replaces only the main database file while the old connection and sidecars remain. On the next open, SQLite replays the old WAL and the observed marker is `old-generation`, not `new-generation`. Atomic rename of the main file alone is therefore not a complete SQLite restore protocol.

The control path quiesces the old connection, checkpoints with `PRAGMA wal_checkpoint(TRUNCATE)`, closes it, removes the old `-wal` and `-shm` sidecars, and only then atomically replaces the main database. It reads back `new-generation`.

A second experiment pins a read snapshot on a separate connection while a writer adds another WAL frame. `wal_checkpoint(TRUNCATE)` reports a busy result (first tuple element is non-zero); the checkpoint helper rejects the result and leaves the WAL in place. After the reader rolls back and closes, retrying the checkpoint succeeds. Therefore, a restore coordinator must quiesce readers as well as writers and must not treat a busy checkpoint as permission to remove sidecars or publish the staged file.

## Reproduction

```sh
python benchmarks/probe_sqlite_restore_stale_wal.py
pytest -q tests/test_sqlite_restore_stale_wal_probe.py
```

The probe is intentionally destructive only inside a temporary directory. It does not call HUMANITY OS backup/restore code and does not modify application state.

## Candidate restore contract

A production restore design should, at minimum:

1. Stop admission of new database work and quiesce every connection/process that can access the target database, including readers holding snapshots.
2. Checkpoint the old database and verify the checkpoint result; if SQLite reports busy or incomplete progress, retain the sidecars and retry only after all blocking readers/writers have closed.
3. Close all connections before manipulating files.
4. Build and validate the restored database at a staging path on the same filesystem as the destination. Run integrity and application-level schema / migration checks against the staged file.
5. Ensure no old target `-wal` or `-shm` can be associated with the new main file. Remove stale sidecars only after all old users are closed and the checkpoint has completed.
6. Publish with an atomic same-filesystem replacement, then fsync the parent directory where the platform supports it.
7. Reopen through the normal connection factory and perform a read-only post-publication health check before reopening service admission.

The exact rollback and crash-recovery state machine still needs a separate design: process termination between sidecar removal and replacement, disk-full during staging, filesystem durability semantics, Windows file-handle behavior, and multiple processes must be tested explicitly. A backup of the pre-restore database must remain available until post-publication verification succeeds.

## Evidence limits

This is a deterministic single-process filesystem/SQLite experiment on the local runtime, not a production benchmark or proof of cross-platform durability. It does not test encrypted-envelope verification, passphrase handling, restore authorization, concurrent multi-process writers, power-loss durability, network filesystems, or HUMANITY OS restore integration. The reader-blocking case uses two connections in one process and does not establish cross-process locking behavior. No production code or defaults are changed. Treat the sequence above as a candidate contract for review, not as an approved implementation.
