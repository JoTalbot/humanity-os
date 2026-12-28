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

The focused tests open the backup directory, rename it, replace its former
pathname with a symlink to an attacker-controlled sibling, and run cleanup
through the pinned descriptor. The matching staging file is removed from the
original directory; the symlink target remains untouched. Additional cases
check that symlink entries, hard-linked entries, and a symlink used as the
backup-directory component are rejected or skipped. The maintenance-lock
regressions also verify that a hard-linked lock file is rejected and that a
cooperating lock holder causes cleanup to return `busy` without deleting a
staging file; cleanup succeeds after the lock is released.

Run:

```sh
pytest -q tests/test_sqlite_backup_cleanup_dirfd.py
```

## Finding and limits

A pinned directory descriptor prevents a later replacement of the directory's
pathname from redirecting cleanup into a different directory. Relative unlink
also avoids re-resolving parent path components for each entry. The lock
protocol remains cooperative: all writers must use the same persistent lock
file and hold it from before stage creation through publication.

This is not a complete hostile-directory defense. A process that can mutate
the contents of the same backup directory may still replace a matching name
between the metadata check and `unlinkat`; the unlink would remove the
replacement entry within the pinned directory. A process able to replace the
maintenance-lock pathname can also split cooperating processes across lock
inodes. The prototype therefore retains the application-private-directory
assumption. It does not establish power-loss durability, SQLite publication
correctness, filesystem crash semantics, network-filesystem behavior, Windows
portability, or universal `O_NOFOLLOW` support. The caller must acquire the
descriptor from a trusted parent directory and keep it open for the full
operation.

No production backup path, schema, API, runtime, or deployment behavior is
changed. This is research-only evidence.


## Lock-path replacement experiment

The cooperative lock is an inode lock, not a lock on the directory entry's
name. The regression
`test_replaced_lock_path_splits_cooperating_writer_from_cleanup` acquires
`flock` on the maintenance lock, renames that locked inode away, and leaves
the expected lock pathname absent. A staging file is then created while the
writer still holds its original lock. Cleanup recreates and locks a new inode
at the expected pathname, considers the lock available, and removes the
staging file despite the writer's still-held lock.

This is a deliberate adversarial demonstration of the documented
application-private-directory assumption, not an accepted concurrency
contract. A persistent lock file is safe only when untrusted processes cannot
rename, unlink, or replace its directory entry. Checking `st_nlink` on the
opened descriptor does not establish pathname continuity or prevent this
split. The prototype does not attempt to repair hostile directory permissions
or provide a kernel-enforced lock-name guarantee.
