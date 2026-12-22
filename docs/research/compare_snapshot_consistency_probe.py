#!/usr/bin/env python3
"""Demonstrate SQLite snapshot consistency for multi-root read batches.

Isolated stdlib experiment; not a HUMANITY OS integration test.
WAL is explicit so a writer can commit while a reader holds a snapshot.
"""
from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path


def connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=2.0, isolation_level=None)
    connection.execute("PRAGMA busy_timeout = 2000")
    return connection


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="humanity-snapshot-") as directory:
        path = Path(directory) / "snapshot.sqlite3"
        setup = connect(path)
        mode = setup.execute("PRAGMA journal_mode = WAL").fetchone()[0]
        assert mode.lower() == "wal", mode
        setup.execute("CREATE TABLE graph_nodes (id TEXT PRIMARY KEY)")
        setup.execute("INSERT INTO graph_nodes(id) VALUES ('root-a')")
        setup.close()

        # Independent connections model per-root reads with no shared snapshot.
        first = connect(path)
        first_count = first.execute("SELECT COUNT(*) FROM graph_nodes").fetchone()[0]
        first.close()
        writer = connect(path)
        writer.execute("INSERT INTO graph_nodes(id) VALUES ('root-b')")
        writer.close()
        second = connect(path)
        second_count = second.execute("SELECT COUNT(*) FROM graph_nodes").fetchone()[0]
        second.close()
        assert (first_count, second_count) == (1, 2)

        # One read transaction retains its snapshot across a concurrent commit.
        reader = connect(path)
        reader.execute("BEGIN")
        snapshot_first = reader.execute(
            "SELECT COUNT(*) FROM graph_nodes"
        ).fetchone()[0]
        writer = connect(path)
        writer.execute("INSERT INTO graph_nodes(id) VALUES ('root-c')")
        writer.close()
        snapshot_second = reader.execute(
            "SELECT COUNT(*) FROM graph_nodes"
        ).fetchone()[0]
        reader.execute("COMMIT")
        reader.close()

        latest = connect(path)
        latest_count = latest.execute("SELECT COUNT(*) FROM graph_nodes").fetchone()[0]
        latest.close()
        assert (snapshot_first, snapshot_second) == (2, 2)
        assert latest_count == 3
        print(f"journal_mode={mode}")
        print(f"independent_root_reads={first_count},{second_count}")
        print(f"shared_snapshot_reads={snapshot_first},{snapshot_second}")
        print(f"after_writer_commit={latest_count}")
        print("PASS: shared read transaction retained one stable snapshot")


if __name__ == "__main__":
    main()
