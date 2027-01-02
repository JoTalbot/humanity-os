# SQLite backup atomic-publication crash window

**Status:** research prototype; POSIX/local-filesystem assumptions; no production behavior change.  
**Owner:** Agent 5  
**Date:** 2026-12-28

## Question

Does writing a SQLite backup directly to its final pathname expose a partially written artifact to readers or leave the prior known-good backup unavailable after a failed backup? What additional durability boundary exists after an atomic rename?

## Prototype

`research_prototypes/sqlite_backup_publication.py` implements this sequence:

1. Create a unique staging file in the destination directory (same filesystem).
2. Open the existing source database through a SQLite URI with `mode=ro`, then use SQLite's online backup API to populate the staging database.
3. Run `PRAGMA integrity_check` and `PRAGMA foreign_key_check` against the staged copy.
4. Close SQLite handles and `fsync()` the staging file.
5. Atomically replace the destination with `os.replace()`.
6. `fsync()` the containing directory to persist the name replacement on POSIX filesystems.

The read-only URI is a second line of defense after the initial regular-file preflight: if the source disappears between validation and SQLite open, SQLite must fail rather than silently create a new empty database. The regression injects that exact interleaving and verifies the previous destination remains intact and staging artifacts are removed. This prevents accidental creation on a missing source; it does not bind the path to a stable inode against every concurrent replacement.

The URI is built with `Path.as_uri()` rather than raw path interpolation. This matters because characters such as spaces, `#`, and `?` have syntax in SQLite URI filenames; an unescaped path could open a different filename or fail unexpectedly. A regression publishes from and to paths containing these reserved characters.

Failures before step 5 leave the prior destination untouched and remove staging artifacts. A failure at step 6 is materially different: the new pathname is already visible, but persistence of that directory entry across sudden power loss is uncertain. The prototype raises `PublicationDurabilityUncertain` rather than pretending the old destination is still present or attempting a risky rollback.

The source/destination guard rejects identical resolved paths and existing aliases that refer to the same filesystem object (including hard links). This is a preflight guard, not a concurrency-safe exclusion: a hostile concurrent path replacement between the check and SQLite open remains outside the prototype's threat model.

## Test matrix

`tests/test_sqlite_backup_publication.py` injects failures at staging-file fsync, replace, and post-replace directory-fsync boundaries. The pre-replace cases verify that the prior destination remains readable and staging artifacts are cleaned; the post-replace case verifies that the new pathname is visible while durability is reported as uncertain. The suite also verifies the staged copy, rejects foreign-key violations while preserving the old destination, exercises source removal between preflight and SQLite open, confirms URI-safe handling of paths containing reserved characters, rejects missing source paths without replacing the destination, and rejects direct-path, symlink-resolved, and hard-link aliases.

Run:

```sh
pytest -q tests/test_sqlite_backup_publication.py
```

## Interpretation and limits

- Same-directory staging avoids cross-filesystem rename failures; it does not guarantee that the filesystem or storage device honors flushes correctly.
- `os.replace()` gives atomic namespace replacement on the tested POSIX/local-filesystem model, not a universal power-loss durability guarantee.
- File `fsync()` before rename and directory `fsync()` after rename address different persistence objects: file contents versus the directory entry.
- A directory-fsync failure occurs after the new file becomes visible. Callers must treat the outcome as uncertain and reconcile by reopening/verifying the destination; they must not assume rollback.
- Existing processes with an already-open destination file descriptor may continue reading the old inode after replacement. This is expected POSIX behavior and requires an explicit reader coordination policy if consumers keep long-lived SQLite connections.
- The prototype does not preserve destination ownership, ACLs, extended attributes, or mode bits; the staging file inherits secure `mkstemp` permissions. Production adoption would need an explicit metadata policy.
- The tests inject Python exceptions; they do not emulate kernel panic, device-cache loss, filesystem journaling modes, or actual power interruption.
- The alias check is not a defense against concurrent path mutation; production code would need directory/file-descriptor-relative operations and an explicit trusted-directory policy if that threat matters.
- This is not a backup authenticity mechanism and does not cover external sidecar files or application-level restore semantics.

## Decision

Keep production backup behavior unchanged. Before adoption, run process-kill and filesystem-specific crash experiments on supported deployment storage, define metadata and reader-coordination policies, and test restore through the actual application store.

## Crash-leftover staging inspection

A process terminated with `SIGKILL`, host crash, or power loss cannot run the publisher's `finally` cleanup. It may leave a same-directory `.<destination>.<random>.staging` file (and, depending on SQLite journal mode/timing, adjacent SQLite sidecars). A follow-up prototype helper, `find_stale_staging_files()`, reports old regular staging files matching one destination's exact prefix/suffix. It uses `lstat()` so symlinks are not followed, sorts results deterministically, and never deletes, renames, opens, or modifies candidates.

This deliberately stops short of automatic garbage collection. File age is only a heuristic: a valid backup operation can run longer than the configured age, and without a durable per-operation lease/lock or process identity protocol a scanner cannot prove that an old staging file is abandoned. Production cleanup would need coordination with publishers (for example, an exclusive lock/lease with crash-safe ownership semantics), a retention grace period, and a policy for SQLite sidecars. Until then, report-only inspection is safe; deletion is an operator-controlled action after confirming no publisher owns the candidate.

Tests use fixed mtimes to verify stale-vs-recent selection, destination-specific matching, symlink exclusion, deterministic output, and non-mutation. They do not simulate SIGKILL or power loss; a future integration experiment should kill a subprocess during each publication phase and inspect resulting artifacts on each supported filesystem.


The report-only scanner rejects non-finite age thresholds and explicit clock values (NaN, positive infinity, and negative infinity). These values do not define a meaningful cutoff and could otherwise silently classify every candidate as stale or recent depending on comparison behavior. The scanner accepts only finite timestamps and a finite, non-negative age threshold.


The scanner also treats a destination-directory disappearance between its directory preflight and iteration as an empty result. Candidate disappearance during `lstat()` is likewise ignored. This keeps the report-only inspection operation race-tolerant without following symlinks or mutating the filesystem; permission and other unexpected I/O errors still propagate to the caller.


## WAL-mode source coverage

A focused regression keeps a source connection open in WAL mode, commits a row, confirms that non-empty WAL frames remain before checkpoint/connection close, and then publishes a backup through the read-only online-backup path. The resulting standalone backup must contain the committed row and pass PRAGMA integrity_check. Keeping the writer connection open is deliberate: closing the last connection could checkpoint or remove the WAL and would not prove that the backup API reads committed WAL state. This test covers a normal committed-WAL case; it does not model concurrent write churn, long-running readers, busy-handler policy, or filesystem crash behavior.

## Existing-reader behavior across replacement

A focused regression holds an explicit read transaction open on the old destination while publishing a replacement. The established SQLite connection continues reading the old database inode, while a fresh connection opened through the destination pathname sees the new database. This is expected POSIX rename behavior, not a partial-write condition. Consumers that retain long-lived SQLite connections therefore need a coordination/reopen policy if they require all readers to observe the newest backup generation.
