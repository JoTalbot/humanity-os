# SQLite restore process-crash windows

## Research question

What remains available when a process terminates at critical boundaries in `KnowledgeStore.restore()`?

This follow-up exercises the production restore method in disposable temporary databases. It complements the static sequence audit in [SQLite restore replacement durability](SQLITE_RESTORE_REPLACEMENT_DURABILITY.md), but does not simulate power loss or a full machine reset.

## Method

`benchmarks/probe_sqlite_restore_crash_windows.py` creates independent file-backed stores:

- the active database contains `old-generation`;
- the verified restore source contains `new-generation`.

A child interpreter invokes the real `KnowledgeStore.restore()` method and terminates itself with `os._exit()` at five boundaries:

1. `after_checkpoint`: immediately after the active database WAL checkpoint returns successfully;
2. `after_sidecar_cleanup`: after the restore method has attempted removal of the active database's `-wal`, `-shm`, and `-journal` sidecars, immediately before replacement;
3. `before_replace`: immediately before the final `os.replace()` call;
4. `after_replace`: immediately after the real replacement syscall returns, before dependent components are reinitialized;
5. `after_initialise`: after the new database has been installed and `KnowledgeStore._initialise()` returns, before graph, assessment, and reasoning components are initialized.

The parent reopens the active database, checks its application-level generation marker, runs `PRAGMA integrity_check`, verifies the pre-restore safety backup through a read-only connection, and counts abandoned staging files.

## Contract under test

- Crashes after checkpoint, after sidecar cleanup, and immediately before replacement leave the old active database readable and intact.
- Crashes immediately after replacement and after store reinitialization leave the new active database readable and intact.
- The pre-restore safety backup remains independently verifiable in all five cases and contains exactly the old generation.
- A pre-replacement crash can leave an orphaned stage because Python `finally` cleanup does not run after `os._exit()`.
- A post-replacement crash does not leave the stage at its temporary name because the rename consumed that directory entry.

The probe reports `PASS` only when all observations hold. It intentionally does not require automatic cleanup of abandoned stages; no startup cleanup policy is asserted or implemented here.

## Evidence limits

This is a same-host process-termination test on the runtime executing the probe. It does not simulate sudden power loss, kernel panic, storage-controller cache loss, filesystem journal replay, network filesystems, Windows open-handle behavior, or every interruption point in restore. It does not test encrypted-backup envelope recovery or concurrent service access. The `os.replace()` boundary is controlled in a child process, but the kernel and storage stack remain running.

A successful process-crash result establishes neither directory-entry durability after power loss nor a platform-independent guarantee. The separate owner-deferred clean-machine and crash-recovery acceptance remains unvalidated.

## Reproduction

```bash
python benchmarks/probe_sqlite_restore_crash_windows.py
pytest -q tests/test_sqlite_restore_crash_windows.py
```

No production code, restore policy, cleanup policy, filesystem configuration, or release behavior is changed.
