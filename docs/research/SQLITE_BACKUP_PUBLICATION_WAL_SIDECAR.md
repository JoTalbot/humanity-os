# SQLite backup publication with a live destination WAL

**Status:** research characterization; no production behavior change.  
**Owner:** Agent 5  
**Date:** 2026-12-28

## Finding

The atomic-publication prototype handles the main database pathname as if it
were the complete SQLite artifact. That assumption is false when the existing
destination has a live WAL journal.

A destination can have three relevant pathnames:

- `backup.sqlite` — the main database file;
- `backup.sqlite-wal` — committed WAL frames belonging to the old database;
- `backup.sqlite-shm` — the WAL shared-memory index.

Replacing only `backup.sqlite` leaves the sidecars at their existing names.
A fresh SQLite connection can then apply the stale WAL to the newly published
main database and return the old generation. In a local deterministic
reproduction, this remained observable even after the old connection closed.
Notably, `PRAGMA integrity_check` still returned `ok`: structural integrity
does not prove that the opened database is the intended backup generation.

## Reproduction

`tests/test_sqlite_backup_publication_wal_sidecar.py`:

1. Create an existing destination in WAL mode and commit an old-generation row
   while retaining the old connection.
2. Create a standalone source database containing a different generation.
3. Publish the source over the destination with the atomic-replace prototype.
4. Open a fresh connection through the destination pathname.
5. Observe the old-generation row, not the new-generation row.
6. Close the old connection and reopen; the stale generation can remain visible
   while `integrity_check` still succeeds.

This is distinct from the already documented POSIX inode behavior. An existing
reader retaining the old inode is expected. Here, a *new* reader resolving the
replaced pathname can still be directed through a stale sidecar and observe
the old logical generation.

## Consequences

- Atomic rename of the main database file alone is not a safe publication
  protocol when destination WAL/SHM sidecars may exist.
- A successful `integrity_check` is insufficient as a generation check.
- Blindly unlinking sidecars is not a safe generic fix while old connections
  may still be using them.
- The publication contract needs explicit reader/writer exclusion and a
  quiescence protocol, or a generation-based design (immutable uniquely named
  database files plus an atomically published manifest/pointer). Old
  generations should only be reclaimed after readers can no longer hold them.

## Scope and limitations

This is a local SQLite/POSIX characterization, not a claim that every filesystem
or SQLite build behaves identically. It does not change production
`KnowledgeStore.backup()` or restore behavior. The regression deliberately
captures the observed failure mode rather than treating stale-WAL replay as
acceptable product behavior.

Before production adoption, test the exact protocol with independent processes,
live WAL readers/writers, crash points, and the supported deployment
filesystems. A generation identifier stored inside the database and checked
after open would help detect a mismatch, but would not by itself make sidecar
replacement safe.

## Decision

Decision: close

This is a duplicate of `SQLITE_RESTORE_WAL_SIDECARS`: both probes reproduce stale WAL replay after replacing only the main database file while old destination sidecars remain. The fresh-reader observation adds useful characterization but no new production contract or distinct adoption path. Keep the prototype research-only; do not adopt main-file replacement as a complete SQLite publication protocol until sidecar ownership, reader quiescence, generation identity, and crash recovery are specified and tested.
