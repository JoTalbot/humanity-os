"""Research prototype for atomically publishing a validated SQLite backup.

This module is intentionally not wired into the application backup path.
It targets local filesystems with POSIX-style file and directory fsync support.
"""

from __future__ import annotations

import os
import sqlite3
import stat
import tempfile
from pathlib import Path


def _backup_to_path(source: sqlite3.Connection, temporary_path: Path) -> None:
    destination = sqlite3.connect(temporary_path, timeout=5, isolation_level=None)
    try:
        source.backup(destination)
        journal_mode = destination.execute("PRAGMA journal_mode=DELETE").fetchone()
        if journal_mode is None or journal_mode[0].lower() != "delete":
            raise sqlite3.DatabaseError("backup destination did not leave WAL mode")
    finally:
        destination.close()


def _validate_backup_file(path: Path) -> None:
    with path.open("rb") as database_file:
        header = database_file.read(16)
    if header != b"SQLite format 3\x00":
        raise sqlite3.DatabaseError("backup file has no valid SQLite database header")

    database_uri = f"{path.resolve().as_uri()}?mode=ro"
    destination = sqlite3.connect(database_uri, uri=True, timeout=5)
    try:
        integrity = destination.execute("PRAGMA integrity_check").fetchone()
        if integrity is None or integrity[0] != "ok":
            raise sqlite3.DatabaseError("backup integrity_check did not return ok")
        journal_mode = destination.execute("PRAGMA journal_mode").fetchone()
        if journal_mode is None or journal_mode[0].lower() != "delete":
            raise sqlite3.DatabaseError("published backup is not standalone DELETE mode")
    finally:
        destination.close()


def _fsync_file(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _fsync_directory(path: Path) -> None:
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    descriptor = os.open(path, flags)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def publish_sqlite_backup(
    source: sqlite3.Connection, destination_path: str | os.PathLike[str]
) -> Path:
    """Create, validate, sync, then atomically replace a backup destination.

    The temporary file is created beside the destination so os.replace stays
    on one filesystem. A pre-publication failure leaves an existing destination
    untouched. A process crash can leave an orphaned temporary file; callers
    should apply an explicit age- and ownership-aware cleanup policy.

    This does not make a source database and backup transactionally atomic,
    and it cannot promise power-loss durability on filesystems that do not
    honor the required fsync/rename semantics. The caller must not point the
    destination at the same database file used by the source connection.
    """
    destination = Path(destination_path)
    parent = destination.parent
    if not parent.is_dir():
        raise FileNotFoundError(f"backup parent directory does not exist: {parent}")
    if destination.exists() and destination.is_dir():
        raise IsADirectoryError(destination)

    existing_mode = None
    try:
        existing_mode = stat.S_IMODE(destination.stat().st_mode)
    except FileNotFoundError:
        pass

    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".sqlite-backup-tmp", dir=parent
    )
    os.close(descriptor)
    temporary = Path(temporary_name)
    published = False
    try:
        _backup_to_path(source, temporary)
        _validate_backup_file(temporary)
        if existing_mode is not None:
            os.chmod(temporary, existing_mode)
        _fsync_file(temporary)
        os.replace(temporary, destination)
        published = True
        _fsync_directory(parent)
        return destination
    finally:
        if not published:
            for candidate in (
                temporary,
                Path(f"{temporary}-wal"),
                Path(f"{temporary}-shm"),
                Path(f"{temporary}-journal"),
            ):
                try:
                    candidate.unlink()
                except FileNotFoundError:
                    pass
