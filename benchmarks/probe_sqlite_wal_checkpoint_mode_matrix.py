"""Characterize SQLite WAL checkpoint modes while a reader pins a snapshot.

Run: python benchmarks/probe_sqlite_wal_checkpoint_mode_matrix.py
This is a local mechanism probe, not a production SLO or durability test.
"""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

MODES = ("PASSIVE", "FULL", "RESTART", "TRUNCATE")


def _checkpoint(connection: sqlite3.Connection, mode: str, wal_path: Path) -> dict[str, int]:
    if mode not in MODES:
        raise ValueError("unsupported_checkpoint_mode")
    row = connection.execute(f"PRAGMA wal_checkpoint({mode})").fetchone()
    if row is None or len(row) != 3:
        raise RuntimeError("checkpoint returned an invalid status row")
    return {
        "busy": int(row[0]),
        "log_frames": int(row[1]),
        "checkpointed_frames": int(row[2]),
        "wal_bytes": os.path.getsize(wal_path) if wal_path.exists() else 0,
    }


def run_case(mode: str) -> dict[str, Any]:
    """Run one checkpoint mode against an independently prepared pinned snapshot."""
    with tempfile.TemporaryDirectory(prefix="sqlite-wal-checkpoint-mode-") as directory:
        database = Path(directory) / "probe.sqlite"
        wal_path = Path(f"{database}-wal")
        writer = sqlite3.connect(database, timeout=0)
        reader: sqlite3.Connection | None = None
        try:
            writer.execute("PRAGMA journal_mode=WAL")
            writer.execute("PRAGMA wal_autocheckpoint=0")
            writer.execute("CREATE TABLE payload (value TEXT NOT NULL)")
            writer.execute("INSERT INTO payload VALUES ('before-reader')")
            writer.commit()

            reader = sqlite3.connect(database, timeout=0)
            reader.execute("BEGIN")
            pinned_value = reader.execute("SELECT value FROM payload").fetchone()[0]

            writer.executemany(
                "INSERT INTO payload VALUES (?)",
                [(f"after-reader-{index}",) for index in range(64)],
            )
            writer.commit()
            while_pinned = _checkpoint(writer, mode, wal_path)

            # Re-read through the same transaction: checkpointing must not
            # silently advance or invalidate the reader's established snapshot.
            pinned_value_after_checkpoint = reader.execute(
                "SELECT value FROM payload"
            ).fetchone()[0]
            writer_visible_rows = int(
                writer.execute("SELECT COUNT(*) FROM payload").fetchone()[0]
            )

            reader.rollback()
            reader.close()
            reader = None
            after_release = _checkpoint(writer, "TRUNCATE", wal_path)
            return {
                "mode": mode,
                "sqlite_version": sqlite3.sqlite_version,
                "pinned_snapshot_value": pinned_value,
                "pinned_snapshot_value_after_checkpoint": pinned_value_after_checkpoint,
                "writer_visible_rows": writer_visible_rows,
                "while_reader_pinned": while_pinned,
                "after_reader_release": after_release,
            }
        finally:
            if reader is not None:
                reader.rollback()
                reader.close()
            writer.close()


def run_probe() -> dict[str, Any]:
    return {
        "result": "CHARACTERIZATION",
        "sqlite_version": sqlite3.sqlite_version,
        "cases": [run_case(mode) for mode in MODES],
    }


def main() -> None:
    print(json.dumps(run_probe(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
