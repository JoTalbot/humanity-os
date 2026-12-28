# SQLite backup source-path identity under symlink replacement

**Status:** research-only Linux/POSIX prototype; no production behavior change.  
**Owner:** Agent 5  
**Date:** 2026-12-28

## Question

Does resolving and validating a SQLite source pathname before opening it bind the later SQLite connection to the same filesystem object? What happens if a symlink is replaced between preflight and SQLite's read-only open?

## Experiment

`benchmarks/probe_sqlite_backup_source_path_identity.py` creates two valid SQLite databases with distinct marker rows. A source alias initially points to the original database. The probe:

1. Resolves and stats the alias target (the preflight identity).
2. Opens that resolved file with `O_NOFOLLOW` and retains the descriptor.
3. Replaces the alias symlink so it points to a different, also-valid database.
4. Opens SQLite through the alias URI and snapshots it with `Connection.backup()`.
5. Opens SQLite through `/proc/self/fd/<descriptor>` and snapshots that object too.

## Observed result

Local reproduction on the current Linux/Python/SQLite environment:

- Reopening the pathname after symlink replacement returned `replacement-inode`.
- Opening through the retained descriptor returned `original-inode`.
- The descriptor's device/inode identity remained unchanged across the path swap.

The result demonstrates a pathname TOCTOU boundary: `Path.resolve()`, `is_file()`, and a prior `stat()` do not bind a later SQLite open to that same object. A read-only SQLite URI prevents accidental database creation, but it does not prevent the path from resolving to a different valid database.

## WAL sidecar follow-up

A second experiment keeps independent writer connections open to two WAL-mode databases so that each committed marker remains represented by its own `-wal` sidecar. It then swaps the source symlink after opening a descriptor to the original database and compares ordinary-path and descriptor-backed online backups.

Observed on the current Linux/Python/SQLite environment:

- The ordinary pathname followed the replacement and returned `replacement-wal`.
- The `/proc/self/fd/<descriptor>` URI returned `original-wal`.
- Both source WAL sidecars remained present during the read.

This is evidence that, on this tested stack, SQLite resolves the descriptor-backed database path to the original database's directory when locating its WAL sidecar. It closes the narrow uncertainty raised by the first probe, but it is **not** a portability guarantee or proof of correct behavior under concurrent checkpointing, SHM lock contention, descriptor reuse, mount changes, or every SQLite VFS/build. The probe keeps writer connections open to preserve the WAL files; it does not simulate power loss or a hostile actor replacing sidecar files independently.

## Reproduction and regression

```sh
python benchmarks/probe_sqlite_backup_source_path_identity.py
pytest -q tests/test_sqlite_backup_source_path_identity.py
```

The pytest regressions pin both outcomes: the mutable pathname follows the replacement, while the descriptor-backed URI continues to read the preflight inode. The WAL regression separately verifies that the descriptor-backed online backup sees the original database's committed WAL row after the alias swap.

## Security and operational implications

- Treat source-path preflight as validation of a name at one instant, not as stable object identity.
- If the backup directory or source path can be mutated by another actor, use a trusted directory descriptor and a reviewed descriptor-relative open strategy; keep the opened object bound for the lifetime of the SQLite operation.
- Do not assume that `mode=ro` is an identity or authorization check.
- Any descriptor-based production design must separately define WAL/SHM handling, permissions, ownership, locking, platform support, and source consistency semantics.
- The Linux procfs result is promising for WAL sidecar resolution, but must not be generalized to other operating systems or SQLite VFS implementations without targeted tests.
- The probe does not establish authenticity, authorization, crash durability, or power-loss behavior.

## Decision

Keep production behavior unchanged. This is a focused threat-model result for the existing backup publication prototype's documented concurrent-path-mutation limitation. A production mitigation requires a separate portability and WAL/SHM concurrency design review.
