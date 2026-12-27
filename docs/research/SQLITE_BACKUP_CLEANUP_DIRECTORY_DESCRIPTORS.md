# SQLite backup cleanup with pinned directory descriptors

## Research question

The original research cleanup uses `os.scandir(directory)`, checks an entry
without following symlinks, then unlinks `entry.path`. The multi-process
follow-up established that a cooperating writer's persistent `flock` blocks
cleanup and that process death releases the lock. This experiment isolates a
different boundary: can cleanup remain attached to the originally opened
backup directory if its pathname is renamed or replaced?

## Prototype

`benchmarks/probe_sqlite_backup_cleanup_dirfd.py` opens a child directory
relative to a trusted parent descriptor with `O_DIRECTORY | O_NOFOLLOW`.
The returned descriptor pins the directory inode. Lock open, enumeration,
metadata lookup, and unlink are then relative to that descriptor
(`dir_fd` operations, analogous to `openat`/`fstatat`/`unlinkat`).

The focused test opens the backup directory, renames it, replaces its former
pathname with a symlink to an attacker-controlled sibling, and runs cleanup
through the pinned descriptor. The matching staging file is removed from the
original directory; the symlink target remains untouched. Additional cases
check that symlink entries, hard-linked entries, and a symlink used as the
backup-directory component are rejected or skipped.

Run:

```sh
pytest -q tests/test_sqlite_backup_cleanup_dirfd.py
```

## Finding and limits

A pinned directory descriptor prevents a later replacement of the directory's
pathname from redirecting cleanup into a different directory. Relative unlink
also avoids re-resolving parent path components for each entry.

This is not a complete hostile-directory defense. A process that can mutate
the contents of the same backup directory may still replace a matching name
between the metadata check and `unlinkat`; the unlink would remove the
replacement entry within the pinned directory. The prototype therefore
retains the application-private-directory assumption. It does not establish
power-loss durability, SQLite publication correctness, filesystem crash
semantics, network-filesystem behavior, Windows portability, or universal
`O_NOFOLLOW` support. The caller must acquire the descriptor from a trusted
parent directory and keep it open for the full operation.

No production backup path, schema, API, runtime, or deployment behavior is
changed. This is research-only evidence.
