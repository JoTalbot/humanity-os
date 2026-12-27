"""Research-only directory-descriptor SQLite backup orphan cleanup prototype.

The caller must obtain the backup directory descriptor from a trusted parent
using open_backup_directory(). This pins the directory inode across pathname
renames or replacement of the directory's name.
"""
from __future__ import annotations

import fcntl
import os
import re
import stat
from collections.abc import Iterator
from contextlib import contextmanager

LOCK_NAME = ".sqlite-backup-maintenance.lock"
STAGING_PATTERN = re.compile(
    r"^\\.backup-[0-9a-f]{32}\\.sqlite\\.staging(?:-(?:journal|wal|shm))?$"
)


def open_backup_directory(parent_fd: int, name: str) -> int:
    """Open one child directory without following its final path component."""
    if not hasattr(os, "O_DIRECTORY") or not hasattr(os, "O_NOFOLLOW"):
        raise NotImplementedError("O_DIRECTORY and O_NOFOLLOW are required")
    if not name or name in {".", ".."} or os.sep in name:
        raise ValueError("backup directory must be one child name")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    flags |= getattr(os, "O_CLOEXEC", 0)
    descriptor = os.open(name, flags, dir_fd=parent_fd)
    if not stat.S_ISDIR(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        raise NotADirectoryError(name)
    return descriptor


@contextmanager
def maintenance_lock(directory_fd: int, *, blocking: bool = False) -> Iterator[bool]:
    flags = os.O_CREAT | os.O_RDWR
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    descriptor = os.open(LOCK_NAME, flags, 0o600, dir_fd=directory_fd)
    acquired = False
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise OSError("maintenance lock must be a regular single-link file")
        operation = fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB)
        try:
            fcntl.flock(descriptor, operation)
            acquired = True
        except BlockingIOError:
            pass
        yield acquired
    finally:
        if acquired:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def cleanup_orphans_at(directory_fd: int) -> dict[str, object]:
    """Clean matching entries relative to a pinned directory descriptor."""
    removed: list[str] = []
    skipped: list[str] = []
    with maintenance_lock(directory_fd, blocking=False) as acquired:
        if not acquired:
            return {"status": "busy", "removed": removed, "skipped": skipped}
        with os.scandir(directory_fd) as entries:
            for entry in entries:
                if not STAGING_PATTERN.fullmatch(entry.name):
                    continue
                try:
                    metadata = os.stat(
                        entry.name, dir_fd=directory_fd, follow_symlinks=False
                    )
                except FileNotFoundError:
                    continue
                if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
                    skipped.append(entry.name)
                    continue
                # unlinkat semantics: the operation is anchored to directory_fd.
                # A same-directory name replacement between stat and unlink is
                # still possible; the directory must remain application-private.
                try:
                    os.unlink(entry.name, dir_fd=directory_fd)
                except FileNotFoundError:
                    continue
                removed.append(entry.name)
    return {"status": "cleaned", "removed": removed, "skipped": skipped}
