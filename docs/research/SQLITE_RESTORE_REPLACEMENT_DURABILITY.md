# SQLite restore replacement: process atomicity vs crash durability

**Status:** static research audit; no production change proposed.  
**Date:** 2026-12-23  
**Owner:** Agent 5

## Question

What guarantees does the current file-backed SQLite restore path provide when interrupted around its final replacement, and what is not established by the word "atomic"?

## Production path inspected

At `src/humanity_os/store.py:360-422`, `KnowledgeStore.restore()`:

1. Rejects in-memory databases, symlinked active DBs, invalid restore sources, and source/safety paths that alias the active database or SQLite sidecars.
2. Validates the source with `verify_backup()`.
3. Creates a separate pre-restore safety backup with `self.backup(safety)`.
4. Creates the staged database with `tempfile.mkstemp(..., dir=str(database.parent))`, so the staged file and active database are on the same directory/filesystem.
5. Copies the source through SQLite's backup API, verifies the staged copy, and checks its record count.
6. Runs `wal_checkpoint(TRUNCATE)` against the active DB, rejects a busy checkpoint, removes `-wal`, `-shm`, and `-journal`, then calls `os.replace(temporary, database)`.
7. Reinitializes the store and related graph/assessment/reasoning components after replacement.

The same-directory staging plus `os.replace()` is a strong process-level atomic visibility pattern: observers opening the path see the old directory entry or the replacement, rather than a partially copied database file. The pre-replace checkpoint is important because replacing a main DB while stale WAL/journal sidecars remain could cause SQLite to associate old sidecar state with the new file.

## Interruption analysis

| Interruption point | Expected on-disk state after process termination | Evidence / caveat |
|---|---|---|
| Before staging completes | Active DB remains the old DB; temporary stage may remain | Cleanup in `finally` does not run after abrupt process termination; startup cleanup policy is not established here |
| After staging/verification, before checkpoint | Old active DB remains; staged file may remain | Safety backup has already been created |
| After checkpoint and sidecar removal, before `os.replace` | Old active DB remains, now checkpointed; staged file may remain | Assumes SQLite checkpoint completed successfully and all checkpoint connection handles are closed |
| Immediately after `os.replace` | New DB is visible at the active path | The rename is atomic for path visibility on the same filesystem; post-replace component initialization may not yet have run |
| During post-replace initialization | New DB remains active and the method may raise | The safety backup exists, but this method does not automatically roll back the replacement |

This is a source-level sequence analysis, not a process-kill experiment against the full `KnowledgeStore` and not a power-loss test.

## Durability boundary

The implementation does not explicitly call `fsync()` on the staged database file immediately before replacement or on the containing directory after `os.replace()`. SQLite's own journaling and synchronous settings govern database-page durability while SQLite writes the staged file; that does not, by itself, establish that the filesystem rename's directory entry is durable across sudden power loss.

Therefore:

- It is reasonable to describe the final same-filesystem rename as atomic path replacement for process-level visibility.
- It is not justified to claim power-loss durability from `os.replace()` alone.
- The exact guarantee also depends on the OS, filesystem, mount options, storage cache behavior, and SQLite synchronous mode.
- No data-loss defect has been reproduced or established by this static audit.

## Suggested acceptance experiment before changing production

1. Use disposable databases with a known old/new application-level record set and WAL enabled on the active DB.
2. Inject process termination before checkpoint, after checkpoint/sidecar cleanup, immediately before rename, immediately after rename, and during post-replace initialization.
3. After each restart, run `PRAGMA integrity_check`, `KnowledgeStore.verify_backup()`, and application-level record/relationship checks; verify the safety backup remains usable.
4. Run a separate power-cut or VM hard-reset matrix on each supported filesystem. Process termination is not a substitute for power-loss testing.
5. If the supported platform contract requires rename durability, evaluate an explicit staged-file sync before replacement and parent-directory sync after replacement, with platform-specific behavior and tests.

## Recommendation

Keep production code unchanged on this evidence. Retain the distinction between atomic visibility and durable commit in recovery documentation. Treat explicit file/directory syncing and startup cleanup of abandoned restore stages as follow-up design questions, not as proven defects. This audit does not supersede the separate online-backup writer-contention research (R9 / PR #1506).
