#!/usr/bin/env python3
"""Demonstrate how a long-lived SQLite WAL reader pins checkpoint progress.

This is a local semantics experiment, not a production load benchmark.
"""
from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="humanity-os-wal-reader-") as directory:
        database = Path(directory) / "wal-reader.db"
        setup = sqlite3.connect(database)
        mode = setup.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        if str(mode).lower() != "wal":
            raise RuntimeError(f"WAL mode unavailable: {mode!r}")
        setup.execute(
            "CREATE TABLE events (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)"
        )
        setup.commit()
        setup.close()

        reader = sqlite3.connect(database, timeout=2)
        writer = sqlite3.connect(database, timeout=2)
        try:
            reader.execute("PRAGMA query_only = ON")
            reader.execute("BEGIN")
            before = reader.execute("SELECT COUNT(*) FROM events").fetchone()[0]

            for index in range(32):
                writer.execute(
                    "INSERT INTO events(payload) VALUES (?)", (f"event-{index}",)
                )
                writer.commit()

            pinned = writer.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
            during = reader.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            wal_path = Path(f"{database}-wal")
            wal_bytes = wal_path.stat().st_size if wal_path.exists() else 0

            assert before == 0
            assert during == 0, (before, during)
            assert pinned[1] > pinned[2], (
                "expected reader to pin WAL frames",
                pinned,
            )
            assert wal_bytes > 0

            reader.rollback()
            released = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            assert released[1] == 0, released
            assert released[2] == 0, released

            fresh = sqlite3.connect(database)
            after = fresh.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            fresh.close()
            assert after == 32, after

            print(
                "PASS: long-lived reader pins WAL checkpoint progress; "
                "closing it permits truncation"
            )
            print(
                f"reader_rows={during}; committed_rows=32; "
                f"passive_checkpoint(busy,log,checkpointed)={pinned}; "
                f"wal_bytes_while_pinned={wal_bytes}; "
                f"truncate_checkpoint(busy,log,checkpointed)={released}"
            )
        finally:
            reader.close()
            writer.close()


if __name__ == "__main__":
    main()
