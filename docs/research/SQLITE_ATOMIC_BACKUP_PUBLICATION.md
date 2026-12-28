# SQLite backup publication: atomic visibility versus crash durability

## Research question

The online-backup/WAL concurrency probe established that SQLite's backup API can produce a consistent snapshot while independent WAL writes occur. It explicitly did not test abrupt termination, power loss, or publication of a backup over an existing artifact. This follow-up tests the publication boundary: how can a completed snapshot replace an existing backup without exposing a partially copied database?

## Prototype

The research_prototypes/sqlite_atomic_backup.py helper implements a narrow local-filesystem sequence:

1. Create a unique temporary file in the destination directory (same-filesystem rename boundary).
2. Use Connection.backup() to populate it.
3. Switch the destination journal mode to DELETE, close the destination connection, and require PRAGMA integrity_check = ok.
4. Preserve the existing destination's permission bits when replacing it.
5. fsync() the completed temporary database file.
6. Atomically os.replace() the destination path.
7. fsync() the containing directory to persist the rename where the filesystem supports the expected semantics.

The helper is research-only and is not wired into application backup or restore. It requires the destination parent directory to exist and must not be pointed at the same database file held by the source connection.

## Failure model and expected behavior

- Failure before rename: an existing destination remains byte-for-byte unchanged; the temporary artifact is removed during normal exception unwinding.
- Process termination before rename: the previous destination remains the published path, but an orphan temporary file may remain. A separate age-/ownership-aware cleanup policy is required.
- Process termination around rename: the path should resolve to either the old complete artifact or the new complete artifact under same-filesystem atomic rename semantics; this is an atomic-visibility expectation, not a universal power-loss guarantee.
- Failure after rename but before directory fsync: the new artifact may already be visible, but crash durability of the directory entry is uncertain. The helper raises rather than claiming durable publication.
- Power loss, kernel crash, storage-controller cache behavior, network filesystems, unusual VFS implementations, and cross-platform rename/fsync semantics are outside the validated boundary.

## Regression coverage

The focused tests exercise:

- A source with one checkpointed row and one committed WAL-only row; the published backup must contain both.
- Replacement of a prior destination only after successful backup and integrity validation.
- Injected backup failure before validation; the old destination must remain unchanged.
- Invalid temporary database rejection; the old destination must remain unchanged.
- Creation of a new destination when no prior artifact exists.

These are deterministic exception-path tests, not a simulation of power loss or a proof of filesystem crash consistency. The test suite must run on the repository's exact CI environment before any broader claim is made.

## Operational interpretation

Atomic rename protects readers from observing an in-place, partially overwritten destination path when the filesystem provides the documented same-filesystem rename semantics. It does not by itself make the bytes durable. File fsync before rename and directory fsync after rename address different persistence boundaries and both matter to a crash-durability design.

The source snapshot boundary is also distinct from publication: SQLite's backup API determines which committed source state is copied; rename determines when the completed artifact becomes visible under its final name. Neither step makes application metadata, backup manifests, external anchors, and multiple databases one atomic transaction.

## Limitations and next experiments

- No SIGKILL/power-cut test was run by this prototype.
- No crash was injected between file fsync, rename, and directory fsync.
- No recovery scanner or orphan-temp cleanup algorithm is included.
- No checksum manifest, authenticated metadata, anti-rollback witness, encryption, retention policy, or multi-database coordination is included.
- POSIX-oriented directory fsync is used; Windows and non-local filesystems require separate platform-specific validation.
- No production backup/restore behavior, schema, or API changes are proposed.
