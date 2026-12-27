# SQLite restore process-crash windows

## Research question

What remains available if the process terminates immediately before or immediately after the final `os.replace()` in `KnowledgeStore.restore()`?

This follow-up exercises the production restore method in disposable temporary databases. It complements the static sequence audit in [SQLite restore replacement durability](SQLITE_RESTORE_REPLACEMENT_DURABILITY.md), but does not simulate power loss or a full machine reset.

## Method

`benchmarks/probe_sqlite_restore_crash_windows.py` creates two independent file-backed stores:

- the active database contains `old-generation`;
- the verified restore source contains `new-generation`.

A child interpreter invokes the real `KnowledgeStore.restore()` method. The child wraps `os.replace()` and terminates itself with `os._exit()` at one of two boundaries:

1. `before_replace`: after the restore method has prepared and verified the staged database, created its safety backup, checkpointed the active database, and removed old sidecars, but immediately before the replacement syscall;
2. `after_replace`: immediately after the real replacement syscall returns, before the restore method can reinitialize dependent components or return.

The parent reopens the active database, checks its application-level marker, runs `PRAGMA integrity_check`, verifies the pre-restore safety backup, and counts abandoned staging files.

## Contract under test

- A crash before replacement leaves the old active database readable and intact.
- A crash after replacement leaves the new active database readable and intact.
- The pre-restore safety backup remains independently verifiable in both cases.
- A crash before replacement can leave an orphaned staged file because Python `finally` cleanup does not run after `os._exit()`.
- A crash after replacement does not leave the staged file at its temporary name because the rename consumed that directory entry.

The probe reports `PASS` only when all these observations hold. The test intentionally does not require automatic cleanup of abandoned stages; no startup cleanup policy is asserted or implemented here.

## Evidence limits

This is a same-host process-termination test on the runtime executing the probe. It does not simulate sudden power loss, kernel panic, storage-controller cache loss, filesystem journal replay, network filesystems, Windows open-handle behavior, or every interruption point in restore. It does not test encrypted-backup envelope recovery or concurrent service access. The `os.replace()` boundary is controlled in a child process, but the kernel and storage stack remain running.

A successful process-crash result establishes neither directory-entry durability after power loss nor a platform-independent guarantee. The separate owner-deferred clean-machine and crash-recovery acceptance remains unvalidated.

## Reproduction

```bash
python benchmarks/probe_sqlite_restore_crash_windows.py
pytest -q tests/test_sqlite_restore_crash_windows.py
```

No production code, restore policy, cleanup policy, filesystem configuration, or release behavior is changed.
