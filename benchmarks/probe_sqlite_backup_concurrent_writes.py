"""Probe SQLite online-backup restart behavior after a second connection writes.

Run with: python benchmarks/probe_sqlite_backup_concurrent_writes.py
"""

from __future__ import annotations

import sqlite3
import tempfile
from itertools import pairwise
from pathlib import Path


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="sqlite-backup-writer-") as directory:
        root = Path(directory)
        source_path = root / "source.db"
        backup_path = root / "backup.db"

        source = sqlite3.connect(source_path)
        source.execute("PRAGMA journal_mode=WAL")
        source.execute(
            "CREATE TABLE records (id INTEGER PRIMARY KEY, payload TEXT NOT NULL, revision INTEGER NOT NULL)"
        )
        source.executemany(
            "INSERT INTO records(payload, revision) VALUES (?, 0)",
            [(f"{index}:" + "x" * 3000,) for index in range(800)],
        )
        source.commit()

        writer = sqlite3.connect(source_path, timeout=2)
        destination = sqlite3.connect(backup_path)
        progress: list[tuple[int, int, int]] = []
        write_committed = False

        def on_progress(status: int, remaining: int, total: int) -> None:
            nonlocal write_committed
            progress.append((status, remaining, total))
            if len(progress) == 3 and not write_committed:
                writer.execute("UPDATE records SET revision = 1 WHERE id = 1")
                writer.commit()
                write_committed = True

        try:
            source.backup(destination, pages=1, progress=on_progress, sleep=0)
            result = destination.execute(
                "SELECT COUNT(*), SUM(revision) FROM records"
            ).fetchone()
            remaining = [item[1] for item in progress]
            jumps = [
                (index, before, after)
                for index, (before, after) in enumerate(pairwise(remaining), 1)
                if after > before
            ]
            print(f"SQLite: {sqlite3.sqlite_version}")
            print(f"Progress callbacks: {len(progress)}")
            print(f"Restart indicators (callback, remaining before/after): {jumps}")
            print(f"Final callback: {progress[-1]}")
            print(f"Backup rows / revision sum: {result}")
            print(
                "Integrity check:",
                destination.execute("PRAGMA integrity_check").fetchone()[0],
            )
        finally:
            destination.close()
            writer.close()
            source.close()


if __name__ == "__main__":
    main()
