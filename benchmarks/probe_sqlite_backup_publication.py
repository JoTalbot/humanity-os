#!/usr/bin/env python3
"""Synthetic probe for SQLite backup destination publication visibility.

This is a research harness, not production backup code. It compares:
1. direct-to-final creation (the current KnowledgeStore shape), and
2. same-directory staging followed by atomic hard-link publication.

Run: python benchmarks/probe_sqlite_backup_publication.py --rows 20000 --payload-bytes 512
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Callable


def make_source(path: Path, rows: int, payload_bytes: int) -> None:
    payload = "x" * payload_bytes
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE records (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
        connection.executemany(
            "INSERT INTO records(payload) VALUES (?)",
            ((payload,) for _ in range(rows)),
        )


def inspect_final(path: Path) -> dict[str, object]:
    if not path.exists():
        return {"visible": False, "query": "not-visible"}
    try:
        with sqlite3.connect(path) as connection:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            count = connection.execute("SELECT count(*) FROM records").fetchone()[0]
        return {"visible": True, "integrity": integrity, "rows": count}
    except sqlite3.Error as exc:
        return {"visible": True, "query": type(exc).__name__, "error": str(exc)[:160]}


def copy_backup(source_path: Path, target_path: Path, progress: Callable[[], None]) -> None:
    with sqlite3.connect(source_path) as source, sqlite3.connect(target_path) as target:
        source.backup(target, pages=64, progress=lambda status, remaining, total: progress())


def direct_publication(source_path: Path, final_path: Path) -> dict[str, object]:
    observations: list[dict[str, object]] = []
    started = time.perf_counter()
    descriptor = os.open(final_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(descriptor)
    observations.append(inspect_final(final_path))
    copy_backup(source_path, final_path, lambda: observations.append(inspect_final(final_path)))
    elapsed_ms = (time.perf_counter() - started) * 1000
    return {
        "strategy": "direct-final",
        "elapsed_ms": round(elapsed_ms, 3),
        "observations": observations,
        "final": inspect_final(final_path),
    }


def staged_publication(source_path: Path, final_path: Path) -> dict[str, object]:
    observations: list[dict[str, object]] = []
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{final_path.name}.staging-", dir=final_path.parent
    )
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    started = time.perf_counter()
    try:
        copy_backup(source_path, temporary_path, lambda: observations.append(inspect_final(final_path)))
        with sqlite3.connect(temporary_path) as verification:
            integrity = verification.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise sqlite3.DatabaseError(f"integrity check failed: {integrity}")
        with temporary_path.open("rb") as completed:
            os.fsync(completed.fileno())
        # link() publishes the completed inode atomically and fails if final_path exists.
        # Both paths are in the same directory/filesystem by construction.
        os.link(temporary_path, final_path)
        temporary_path.unlink()
        elapsed_ms = (time.perf_counter() - started) * 1000
        return {
            "strategy": "staged-hardlink",
            "elapsed_ms": round(elapsed_ms, 3),
            "observations": observations,
            "final": inspect_final(final_path),
        }
    finally:
        temporary_path.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=20000)
    parser.add_argument("--payload-bytes", type=int, default=512)
    args = parser.parse_args()
    if args.rows < 1 or args.payload_bytes < 0:
        parser.error("rows must be positive and payload-bytes non-negative")

    with tempfile.TemporaryDirectory(prefix="sqlite-backup-publication-") as directory:
        root = Path(directory)
        source = root / "source.sqlite"
        make_source(source, args.rows, args.payload_bytes)
        direct = direct_publication(source, root / "direct.sqlite")
        staged = staged_publication(source, root / "staged.sqlite")
        print(json.dumps({
            "environment": {
                "python": os.sys.version.split()[0],
                "sqlite": sqlite3.sqlite_version,
                "rows": args.rows,
                "payload_bytes": args.payload_bytes,
                "filesystem_root": str(root),
            },
            "results": [direct, staged],
            "interpretation": (
                "Synthetic single-process visibility observations only; not a crash-durability, "
                "multi-process scheduling, network-filesystem, or production workload test."
            ),
        }, indent=2))


if __name__ == "__main__":
    main()
