"""Research-only cooperative upload-spool lock prototype (POSIX local filesystems).

This is deliberately not imported by application code. The directory and lock
file must be protected from untrusted mutation; advisory locks only coordinate
participants that use this exact protocol.
"""
from __future__ import annotations

import contextlib
import os
import stat
from collections.abc import Iterator
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - exercised on non-POSIX platforms
    fcntl = None  # type: ignore[assignment]

_LOCK_NAME = ".humanity-upload-spool.lock"


@contextlib.contextmanager
def spool_lock(
    directory: str | os.PathLike[str], *, exclusive: bool
) -> Iterator[None]:
    """Hold a shared writer or exclusive cleaner lock for one critical section."""
    if fcntl is None:
        raise NotImplementedError("upload spool flock prototype requires POSIX")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    directory_fd = os.open(Path(directory), flags)
    lock_fd: int | None = None
    try:
        lock_fd = os.open(
            _LOCK_NAME,
            os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC,
            0o600,
            dir_fd=directory_fd,
        )
        opened = os.fstat(lock_fd)
        named = os.stat(
            _LOCK_NAME, dir_fd=directory_fd, follow_symlinks=False
        )
        if not stat.S_ISREG(opened.st_mode) or (
            opened.st_dev,
            opened.st_ino,
        ) != (named.st_dev, named.st_ino):
            raise RuntimeError("spool lock must be a stable regular file")
        fcntl.flock(lock_fd, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        # Detect replacement between the pre-lock identity check and lock
        # acquisition. This narrows the race but cannot prevent replacement
        # after this check; directory permissions remain part of the protocol.
        locked = os.fstat(lock_fd)
        named_after_lock = os.stat(
            _LOCK_NAME, dir_fd=directory_fd, follow_symlinks=False
        )
        if (locked.st_dev, locked.st_ino) != (
            named_after_lock.st_dev,
            named_after_lock.st_ino,
        ):
            raise RuntimeError("spool lock entry changed while acquiring lock")
        yield
    finally:
        if lock_fd is not None:
            os.close(lock_fd)
        os.close(directory_fd)


def writer_lock(directory: str | os.PathLike[str]):
    """Shared lock: hold across the complete staged-upload lifecycle."""
    return spool_lock(directory, exclusive=False)


def cleanup_lock(directory: str | os.PathLike[str]):
    """Exclusive lock: hold across enumeration, metadata checks, and unlink."""
    return spool_lock(directory, exclusive=True)
