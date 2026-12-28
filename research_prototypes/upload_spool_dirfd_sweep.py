"""Research-only upload spool sweep anchored to an opened directory descriptor.

This reduces path-substitution risk but is still startup-only: callers must
exclude concurrent spool writers for the entire sweep.
"""
from __future__ import annotations

import errno
import math
import os
import stat
import time
from dataclasses import dataclass
from pathlib import Path

_PREFIX = "humanity-upload-"
_SUFFIX = ".part"


@dataclass(frozen=True)
class SweepResult:
    removed: int
    skipped_recent: int
    skipped_non_regular: int
    vanished: int


def _require_dir_fd_support() -> None:
    required_flags = ("O_DIRECTORY", "O_NOFOLLOW")
    if any(not hasattr(os, flag) for flag in required_flags):
        raise NotImplementedError("directory_no_follow_flags_unavailable")
    if (
        os.listdir not in os.supports_fd
        or os.stat not in os.supports_dir_fd
        or os.unlink not in os.supports_dir_fd
    ):
        raise NotImplementedError("directory_fd_operations_unavailable")


def _sweep_open_directory(
    directory_fd: int, *, cutoff: float
) -> SweepResult:
    removed = skipped_recent = skipped_non_regular = vanished = 0
    for name in os.listdir(directory_fd):
        if not name.startswith(_PREFIX) or not name.endswith(_SUFFIX):
            continue
        try:
            info = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
        except FileNotFoundError:
            vanished += 1
            continue
        if not stat.S_ISREG(info.st_mode):
            skipped_non_regular += 1
            continue
        if info.st_mtime > cutoff:
            skipped_recent += 1
            continue
        try:
            os.unlink(name, dir_fd=directory_fd)
        except FileNotFoundError:
            vanished += 1
        else:
            removed += 1
    return SweepResult(removed, skipped_recent, skipped_non_regular, vanished)


def sweep_orphaned_spools_dirfd(
    directory: Path, *, older_than_seconds: float, now: float | None = None
) -> SweepResult:
    """Remove old matching regular files relative to one pinned directory FD.

    The opened directory remains the target even if its pathname is renamed or
    replaced after open. No child path is resolved through the original root.
    The caller must still prevent active writers from changing directory entries.
    """
    if (
        isinstance(older_than_seconds, bool)
        or not isinstance(older_than_seconds, (int, float))
        or not math.isfinite(older_than_seconds)
        or older_than_seconds <= 0
    ):
        raise ValueError("older_than_seconds must be a finite positive number")
    timestamp = time.time() if now is None else now
    if (
        isinstance(timestamp, bool)
        or not isinstance(timestamp, (int, float))
        or not math.isfinite(timestamp)
    ):
        raise ValueError("now must be a finite number")

    _require_dir_fd_support()
    flags = (
        os.O_RDONLY
        | os.O_DIRECTORY
        | os.O_NOFOLLOW
        | getattr(os, "O_CLOEXEC", 0)
    )
    try:
        directory_fd = os.open(directory, flags)
    except FileNotFoundError as exc:
        raise ValueError("spool directory must exist") from exc
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise ValueError("spool root must be a real directory, not a symlink") from exc
        raise

    try:
        if not stat.S_ISDIR(os.fstat(directory_fd).st_mode):
            raise ValueError("spool root must be a real directory")
        cutoff = float(timestamp) - float(older_than_seconds)
        return _sweep_open_directory(directory_fd, cutoff=cutoff)
    finally:
        os.close(directory_fd)
