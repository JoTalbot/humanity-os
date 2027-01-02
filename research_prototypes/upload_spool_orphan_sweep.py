"""Research-only startup sweep for abandoned upload spool files.

Safe only before any worker accepts uploads and while the spool directory is
exclusively owned by the starting application instance.
"""
from __future__ import annotations

import math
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


def sweep_orphaned_spools(
    directory: Path, *, older_than_seconds: float, now: float | None = None
) -> SweepResult:
    """Remove old regular spool files during an exclusive startup window.

    Deliberately non-recursive and never follows symlinks. Callers must ensure
    no active uploader can create, replace, or refresh entries during the sweep.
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

    try:
        root_info = directory.lstat()
    except FileNotFoundError as exc:
        raise ValueError("spool directory must exist") from exc
    if not stat.S_ISDIR(root_info.st_mode):
        raise ValueError("spool directory must be a real directory, not a symlink")

    cutoff = float(timestamp) - float(older_than_seconds)
    removed = skipped_recent = skipped_non_regular = vanished = 0
    for candidate in directory.iterdir():
        if not candidate.name.startswith(_PREFIX) or not candidate.name.endswith(_SUFFIX):
            continue
        try:
            info = candidate.lstat()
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
            candidate.unlink()
        except FileNotFoundError:
            vanished += 1
        else:
            removed += 1

    return SweepResult(removed, skipped_recent, skipped_non_regular, vanished)
