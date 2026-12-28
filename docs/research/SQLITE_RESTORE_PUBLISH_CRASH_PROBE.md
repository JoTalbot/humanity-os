# SQLite restore publication: process-crash boundary probe

## Question

After a staged SQLite restore has been validated, which database generation is
recoverable if the restoring process exits at each boundary between preparing
the replacement and publishing it?

The existing stale-WAL-sidecar probe demonstrates that replacing only the main
database file while old WAL sidecars remain can resurrect the old generation.
This follow-up tests a candidate ordering: stage and fsync the new database;
checkpoint and close the old database; remove old sidecars; atomically replace
the main file; fsync the parent directory.

## Method

Run:

```sh
python -m research_prototypes.sqlite_restore_publish_crash_probe
pytest -q tests/test_sqlite_restore_publish_crash_probe.py
```

A child process creates an old WAL-backed target containing
`old-generation`, creates a separately committed staged database containing
`new-generation`, and calls `os._exit()` at one of four boundaries:

1. Before checkpointing the old database.
2. After a successful `wal_checkpoint(TRUNCATE)` and closing the old connection.
3. After removing the old `-wal` and `-shm` sidecars, but before replacement.
4. Immediately after `os.replace()`, before parent-directory fsync.

The no-crash control completes the directory fsync. The parent reopens the
target, reads the marker, and runs `PRAGMA integrity_check`.

## Local observation

The deterministic local run produced:

| Exit boundary | Recovered marker | Integrity |
| --- | --- | --- |
| Before checkpoint | old-generation | ok |
| After checkpoint / close | old-generation | ok |
| After sidecar cleanup | old-generation | ok |
| Immediately after replace | new-generation | ok |
| Completed publication | new-generation | ok |

This supports an old-or-new process-crash recovery invariant for this narrow
single-process sequence. The key safety property is that the old database is
fully checkpointed and closed before its sidecars are removed. A crash after
sidecar cleanup but before replacement leaves the old main file self-contained;
a crash after replacement exposes the staged generation.

## Interpretation

- Never remove old WAL/SHM files before a successful checkpoint and closure of
  all connections using the old database.
- A non-zero/busy checkpoint result must abort publication; it is not a
  cleanup success.
- The staged file must be validated before publication. This probe validates
  structural integrity only; application schema, migration, encryption, and
  authorization checks remain separate gates.
- Use same-filesystem replacement. Fsync the staged database before rename and
  fsync the parent directory after rename where supported.
- Keep a recoverable pre-restore backup until the reopened new database passes
  the application's post-publication health checks.

## Evidence limits

This uses process termination, not power loss, kernel crash, storage-controller
failure, or filesystem fault injection. It does not prove rename durability on
any filesystem, Windows semantics, network filesystems, concurrent
multi-process access, or HUMANITY OS restore integration. It does not test
rollback after a post-replacement health-check failure. The sequence is a
research candidate, not an approved production restore protocol.

Research-only. No production code, schema, defaults, or restore behavior is
changed.
