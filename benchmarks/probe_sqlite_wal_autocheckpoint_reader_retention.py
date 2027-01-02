"""Measure WAL growth when auto-checkpoint meets a pinned reader.

Run: python benchmarks/probe_sqlite_wal_autocheckpoint_reader_retention.py
Only the Python standard library is required.
"""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from pathlib import Path


def run_case(*, reader_pinned: bool, batches: int = 6) -> dict[str, object]:
    """Record WAL file size after each commit with a low auto-checkpoint threshold."""
    with tempfile.TemporaryDirectory(prefix="sqlite-autocheckpoint-reader-") as directory:
        database = Path(directory) / "probe.sqlite"
        writer = sqlite3.connect(database, timeout=0)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=10")
        writer.execute("CREATE TABLE payload (value BLOB NOT NULL)")
        writer.commit()

        reader = sqlite3.connect(database, timeout=0) if reader_pinned else None
        if reader is not None:
            reader.execute("BEGIN")
            reader.execute("SELECT count(*) FROM payload").fetchone()

        wal_path = Path(f"{database}-wal")
        sizes: list[int] = []
        for _ in range(batches):
            writer.executemany(
                "INSERT INTO payload VALUES (?)",
                [(b"x" * 3500,) for _ in range(20)],
            )
            writer.commit()
            sizes.append(os.path.getsize(wal_path) if wal_path.exists() else 0)

        if reader is not None:
            reader.rollback()
            reader.close()

        final_checkpoint = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        final_wal_bytes = os.path.getsize(wal_path) if wal_path.exists() else 0
        result = {
            "reader_pinned": reader_pinned,
            "auto_checkpoint_pages": 10,
            "batches": batches,
            "wal_bytes_after_each_commit": sizes,
            "final_truncate": {
                "busy": final_checkpoint[0],
                "log_frames": final_checkpoint[1],
                "checkpointed_frames": final_checkpoint[2],
            },
            "wal_bytes_after_final_truncate": final_wal_bytes,
            "sqlite_version": sqlite3.sqlite_version,
        }
        writer.close()
        return result


def main() -> None:
    print(
        json.dumps(
            [run_case(reader_pinned=True), run_case(reader_pinned=False)],
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
