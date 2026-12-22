"""Research probe: a pinned WAL snapshot delays checkpoint completion.

Run with: python benchmarks/prototype_wal_snapshot_checkpoint_coupling.py
This is a mechanism-level SQLite experiment, not a production-store benchmark.
"""
from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path


def run_probe() -> dict[str, object]:
    with tempfile.TemporaryDirectory() as directory:
        database = Path(directory) / "snapshot-checkpoint.sqlite"
        bootstrap = sqlite3.connect(database, isolation_level=None, timeout=5)
        try:
            mode = bootstrap.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            assert mode.lower() == "wal", mode
            bootstrap.execute(
                "CREATE TABLE item (id INTEGER PRIMARY KEY, value TEXT NOT NULL)"
            )
            bootstrap.execute("INSERT INTO item(value) VALUES ('baseline')")
            bootstrap.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            bootstrap.close()

        reader = sqlite3.connect(database, isolation_level=None, timeout=5)
        writer = sqlite3.connect(database, isolation_level=None, timeout=5)
        try:
            writer.execute("PRAGMA wal_autocheckpoint=0")
            reader.execute("BEGIN")
            snapshot_before = reader.execute(
                "SELECT count(*) FROM item"
            ).fetchone()[0]

            writer.execute("BEGIN")
            writer.executemany(
                "INSERT INTO item(value) VALUES (?)",
                [(f"write-{index}",) for index in range(12)],
            )
            writer.execute("COMMIT")

            snapshot_after = reader.execute(
                "SELECT count(*) FROM item"
            ).fetchone()[0]
            latest_count = writer.execute(
                "SELECT count(*) FROM item"
            ).fetchone()[0]
            passive = writer.execute(
                "PRAGMA wal_checkpoint(PASSIVE)"
            ).fetchone()
            busy, log_frames, checkpointed_frames = passive

            assert snapshot_before == snapshot_after == 1, (
                snapshot_before,
                snapshot_after,
            )
            assert latest_count == 13, latest_count
            assert log_frames > 0, passive
            assert checkpointed_frames < log_frames, passive

            reader.execute("COMMIT")
            truncate = writer.execute(
                "PRAGMA wal_checkpoint(TRUNCATE)"
            ).fetchone()
            assert truncate == (0, 0, 0), truncate

            return {
                "reader_snapshot": (snapshot_before, snapshot_after),
                "writer_latest": latest_count,
                "pinned_passive_checkpoint": (busy, log_frames, checkpointed_frames),
                "released_truncate": truncate,
            }
        finally:
            reader.close()
            writer.close()


if __name__ == "__main__":
    print(run_probe())
