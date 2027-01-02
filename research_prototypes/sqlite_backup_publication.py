"""Research prototype for atomic publication of a verified SQLite backup.

POSIX/local-filesystem experiment only; not production backup policy.
"""
from __future__ import annotations

import math
import os
import sqlite3
import stat
import tempfile
import time
from contextlib import closing
from pathlib import Path


class PublicationDurabilityUncertain(OSError):
    """The replacement is visible, but parent-directory fsync failed."""


def publish_backup(source_path: str | Path, destination_path: str | Path) -> None:
    """Create, verify, fsync, then atomically replace a backup destination.

    The staging file is created beside the destination so os.replace() does
    not cross filesystem boundaries. The destination is unchanged for failures
    before replace. A directory-fsync failure happens after visibility changes
    and is reported separately because rollback would be unsafe.
    """
    source = Path(source_path)
    destination = Path(destination_path)
    parent = destination.parent
    if not parent.is_dir():
        raise FileNotFoundError(parent)
    if not source.exists():
        raise FileNotFoundError(source)
    if not source.is_file():
        raise ValueError("source_must_be_file")
    same_path = source.resolve() == destination.resolve()
    same_inode = (
        source.exists()
        and destination.exists()
        and os.path.samefile(source, destination)
    )
    if same_path or same_inode:
        raise ValueError("source_and_destination_must_differ")

    descriptor, staging_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".staging", dir=parent
    )
    os.close(descriptor)
    staging = Path(staging_name)
    replaced = False
    try:
        # mode=ro closes the check/open race where a source removed after
        # preflight could otherwise be recreated by sqlite3.connect().
        source_uri = f"{source.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(source_uri, uri=True)) as source_db, closing(
            sqlite3.connect(staging)
        ) as target_db:
            source_db.backup(target_db)
            integrity = target_db.execute("PRAGMA integrity_check").fetchone()
            if integrity != ("ok",):
                raise sqlite3.DatabaseError("backup_integrity_check_failed")
            foreign_key_errors = target_db.execute(
                "PRAGMA foreign_key_check"
            ).fetchmany(1)
            if foreign_key_errors:
                raise sqlite3.DatabaseError("backup_foreign_key_check_failed")

        file_fd = os.open(staging, os.O_RDONLY)
        try:
            os.fsync(file_fd)
        finally:
            os.close(file_fd)

        os.replace(staging, destination)
        replaced = True

        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
        try:
            directory_fd = os.open(parent, flags)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError as error:
            raise PublicationDurabilityUncertain(
                "backup_visible_but_directory_fsync_failed"
            ) from error
    finally:
        if not replaced:
            staging.unlink(missing_ok=True)
            Path(f"{staging}-journal").unlink(missing_ok=True)
            Path(f"{staging}-wal").unlink(missing_ok=True)
            Path(f"{staging}-shm").unlink(missing_ok=True)


def find_stale_staging_files(
    destination_path: str | Path,
    *,
    older_than_seconds: float,
    now: float | None = None,
) -> tuple[Path, ...]:
    """Report old regular staging files without deleting or modifying them.

    This is an inspection aid, not an automatic recovery/garbage collector:
    age alone cannot prove that a long-running publisher is dead.
    """
    if not math.isfinite(older_than_seconds) or older_than_seconds < 0:
        raise ValueError("older_than_seconds_must_be_finite_and_non_negative")
    if now is not None and not math.isfinite(now):
        raise ValueError("now_must_be_finite")
    destination = Path(destination_path)
    parent = destination.parent
    if not parent.is_dir():
        return ()
    cutoff = (time.time() if now is None else now) - older_than_seconds
    prefix = f".{destination.name}."
    candidates: list[Path] = []
    try:
        for candidate in parent.iterdir():
            matches_name = candidate.name.startswith(prefix) and candidate.name.endswith(
                ".staging"
            )
            if not matches_name:
                continue
            try:
                metadata = candidate.lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISREG(metadata.st_mode) and metadata.st_mtime <= cutoff:
                candidates.append(candidate)
    except FileNotFoundError:
        # The destination directory may disappear after the is_dir() preflight.
        return ()
    return tuple(sorted(candidates))
