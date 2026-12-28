"""Probe SQLite WAL checkpoint modes against a pinned read snapshot.

Run: python benchmarks/probe_sqlite_wal_checkpoint_modes.py
Only the Python standard library is required.
"""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from pathlib import Path


def run_case(mode: str, *, release_reader: bool) -> dict[str, object]:
    if mode not in {"PASSIVE", "FULL", "RESTART", "TRUNCATE"}:
        raise ValueError(f"unsupported checkpoint mode: {mode}")
    with tempfile.TemporaryDirectory(prefix="sqlite-checkpoint-modes-") as directory:
        database = Path(directory) / "probe.sqlite"
        writer = sqlite3.connect(database, timeout=0)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("CREATE TABLE payload (value BLOB NOT NULL)")
        writer.executemany(
            "INSERT INTO payload VALUES (?)", [(b"seed" * 1024,) for _ in range(8)]
        )
        writer.commit()
        reader = sqlite3.connect(database, timeout=0)
        reader.execute("BEGIN")
        reader.execute("SELECT count(*) FROM payload").fetchone()
        writer.executemany(
            "INSERT INTO payload VALUES (?)", [(b"growth" * 1024,) for _ in range(96)]
        )
        writer.commit()
        if release_reader:
            reader.rollback()
        writer.execute("PRAGMA busy_timeout=0")
        checkpoint = writer.execute(f"PRAGMA wal_checkpoint({mode})").fetchone()
        wal_path = Path(f"{database}-wal")
        wal_bytes = os.path.getsize(wal_path) if wal_path.exists() else 0
        result = {
            "mode": mode, "reader_pinned": not release_reader,
            "busy": checkpoint[0], "log_frames": checkpoint[1],
            "checkpointed_frames": checkpoint[2], "wal_bytes_after": wal_bytes,
            "sqlite_version": sqlite3.sqlite_version,
        }
        reader.close()
        writer.close()
        return result

def main() -> None:
    results = [
        run_case(mode, release_reader=not pinned)
        for pinned in (True, False)
        for mode in ("PASSIVE", "FULL", "RESTART", "TRUNCATE")
    ]
    print(json.dumps(results, indent=2, sort_keys=True))

if __name__ == "__main__":
    main()
