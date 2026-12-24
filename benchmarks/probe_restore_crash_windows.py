"""Synthetic crash-window probe for KnowledgeStore.restore() ordering.

This is a dependency-free model, not an invocation of production restore code.
Run: python benchmarks/probe_restore_crash_windows.py
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

CRASH_POINTS = (
    "after_safety_backup",
    "after_stage_copy",
    "after_checkpoint",
    "after_sidecar_unlink",
    "after_replace",
    "after_reinitialize",
)
WORKER = r"""
import os, sqlite3, sys, tempfile
from pathlib import Path
active, source, safety, crash = map(str, sys.argv[1:])
active, source, safety = Path(active), Path(source), Path(safety)
def backup(src, dst):
    with sqlite3.connect(str(src)) as a, sqlite3.connect(str(dst)) as b:
        a.backup(b)
def integrity(path):
    with sqlite3.connect(str(path)) as c:
        return c.execute("PRAGMA integrity_check").fetchone()[0]
def checkpoint(path):
    with sqlite3.connect(str(path), timeout=10) as c:
        result = c.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        if result and result[0] != 0:
            raise RuntimeError(f"busy checkpoint: {result}")
def stop(point):
    if crash == point:
        os._exit(73)
if integrity(source) != "ok":
    raise RuntimeError("source invalid")
backup(active, safety)
stop("after_safety_backup")
fd, name = tempfile.mkstemp(
    prefix=f".{active.name}.restore-", suffix=".sqlite3", dir=str(active.parent)
)
os.close(fd)
staged = Path(name)
try:
    backup(source, staged)
    if integrity(staged) != "ok":
        raise RuntimeError("staged invalid")
    stop("after_stage_copy")
    checkpoint(active)
    stop("after_checkpoint")
    for suffix in ("-wal", "-shm", "-journal"):
        Path(str(active) + suffix).unlink(missing_ok=True)
    stop("after_sidecar_unlink")
    os.replace(staged, active)
    stop("after_replace")
    with sqlite3.connect(str(active)) as connection:
        connection.execute("CREATE TABLE IF NOT EXISTS initialized(marker TEXT)")
        connection.execute("INSERT INTO initialized VALUES ('ready')")
    stop("after_reinitialize")
finally:
    staged.unlink(missing_ok=True)
"""


def create_database(path: Path, label: str, rows: int = 1_000) -> None:
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute(
            "CREATE TABLE payload(id INTEGER PRIMARY KEY, value TEXT NOT NULL)"
        )
        connection.executemany(
            "INSERT INTO payload(value) VALUES (?)",
            [(f"{label}-{index:06d}",) for index in range(rows)],
        )
        connection.commit()


def inspect_database(path: Path) -> tuple[str, int, str, bool]:
    with sqlite3.connect(path) as connection:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        rows = connection.execute("SELECT COUNT(*) FROM payload").fetchone()[0]
        values = (
            row[0]
            for row in connection.execute("SELECT value FROM payload ORDER BY id")
        )
        digest = hashlib.sha256("\n".join(values).encode()).hexdigest()
        initialized = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='initialized'"
        ).fetchone() is not None
    return integrity, rows, digest, initialized


def main() -> None:
    results = []
    with tempfile.TemporaryDirectory(prefix="humanity-restore-crash-") as directory:
        root = Path(directory)
        for crash_point in CRASH_POINTS:
            case = root / crash_point
            case.mkdir()
            active = case / "active.sqlite3"
            source = case / "source.sqlite3"
            safety = case / "safety.sqlite3"
            create_database(active, "old")
            create_database(source, "new")
            old_digest = inspect_database(active)[2]
            new_digest = inspect_database(source)[2]
            process = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    WORKER,
                    str(active),
                    str(source),
                    str(safety),
                    crash_point,
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            integrity, row_count, digest, initialized = inspect_database(active)
            safety_valid = safety.exists() and inspect_database(safety)[0] == "ok"
            stage_artifacts = sorted(
                path.name for path in case.glob(".active.sqlite3.restore-*")
            )
            state = (
                "old" if digest == old_digest
                else "new" if digest == new_digest
                else "unknown"
            )
            results.append(
                {
                    "crash_point": crash_point,
                    "worker_exit": process.returncode,
                    "active_integrity": integrity,
                    "active_state": state,
                    "active_rows": row_count,
                    "initialized_marker": initialized,
                    "safety_backup_valid": safety_valid,
                    "orphan_stage_artifacts": stage_artifacts,
                }
            )
    print(
        json.dumps(
            {
                "probe": "synthetic_restore_crash_windows",
                "rows_per_database": 1_000,
                "results": results,
                "limits": (
                    "Models the restore ordering with stdlib SQLite; does not "
                    "test production code, power loss, filesystem durability, "
                    "or concurrent live application connections."
                ),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
