"""Probe lock-coordinated cleanup of abandoned SQLite backup staging files.

Research-only POSIX prototype. Every cooperating writer must hold the shared
maintenance lock from before staging-file creation through publication.

Run: python benchmarks/probe_sqlite_backup_orphan_cleanup.py
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import stat
import sys
import tempfile
import uuid
from contextlib import contextmanager
from collections.abc import Iterator
from pathlib import Path

LOCK_NAME = ".sqlite-backup-maintenance.lock"
STAGING_PATTERN = re.compile(
    r"^\.backup-[0-9a-f]{32}\.sqlite\.staging(?:-(?:journal|wal|shm))?$"
)


@contextmanager
def maintenance_lock(directory: Path, *, blocking: bool) -> Iterator[bool]:
    descriptor = os.open(directory / LOCK_NAME, os.O_CREAT | os.O_RDWR, 0o600)
    acquired = False
    try:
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


def cleanup_orphans(directory: Path) -> dict[str, object]:
    removed: list[str] = []
    skipped: list[str] = []
    with maintenance_lock(directory, blocking=False) as acquired:
        if not acquired:
            return {"status": "busy", "removed": removed, "skipped": skipped}
        for entry in os.scandir(directory):
            if not STAGING_PATTERN.fullmatch(entry.name):
                continue
            try:
                metadata = entry.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
                skipped.append(entry.name)
                continue
            Path(entry.path).unlink()
            removed.append(entry.name)
    return {"status": "cleaned", "removed": removed, "skipped": skipped}


def main() -> None:
    if os.name != "posix":
        print(json.dumps({
            "result": "SKIP",
            "reason": "fcntl.flock prototype is POSIX-only",
        }))
        return
    with tempfile.TemporaryDirectory(prefix="sqlite-backup-cleanup-") as temporary:
        root = Path(temporary)
        orphan = root / f".backup-{uuid.uuid4().hex}.sqlite.staging"
        orphan.write_bytes(b"abandoned-stage")
        sidecar = Path(f"{orphan}-journal")
        sidecar.write_bytes(b"abandoned-journal")
        unrelated = root / "notes.txt"
        unrelated.write_text("keep")
        symlink = root / f".backup-{uuid.uuid4().hex}.sqlite.staging"
        symlink.symlink_to(unrelated)

        with maintenance_lock(root, blocking=True) as acquired:
            if not acquired:
                raise RuntimeError("test writer failed to acquire maintenance lock")
            while_active = cleanup_orphans(root)
            preserved_while_active = orphan.exists() and sidecar.exists()
        after_release = cleanup_orphans(root)

        passed = (
            while_active["status"] == "busy"
            and preserved_while_active
            and after_release["status"] == "cleaned"
            and not orphan.exists()
            and not sidecar.exists()
            and symlink.is_symlink()
            and unrelated.read_text() == "keep"
        )
        print(json.dumps({
            "result": "PASS" if passed else "FAIL",
            "platform": sys.platform,
            "while_writer_holds_lock": while_active,
            "after_lock_release": after_release,
            "symlink_preserved": symlink.is_symlink(),
            "unrelated_file_preserved": unrelated.read_text() == "keep",
            "interpretation": (
                "Cleanup skips while a cooperating writer holds the global "
                "advisory lock and removes only matching regular single-link "
                "staging files after the lock is released. POSIX/local-filesystem "
                "prototype only; not a hostile-directory or portability guarantee."
            ),
        }, indent=2))
        if not passed:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
