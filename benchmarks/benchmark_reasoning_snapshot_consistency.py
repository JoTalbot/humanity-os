"""Demonstrate why a reasoning run needs one SQLite read snapshot.

This is a deterministic consistency experiment, not a production benchmark.
Run with: python benchmarks/benchmark_reasoning_snapshot_consistency.py
"""
from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path


def connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=5)
    connection.execute("PRAGMA busy_timeout = 5000")
    return connection


def seed(path: Path) -> None:
    with connect(path) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript(
            """
            CREATE TABLE claims (id TEXT PRIMARY KEY);
            CREATE TABLE relations (id TEXT PRIMARY KEY, claim_id TEXT NOT NULL);
            INSERT INTO claims VALUES ('root');
            INSERT INTO relations VALUES ('edge-1', 'root');
            """
        )


def writer_commit(path: Path) -> None:
    with connect(path) as writer:
        writer.execute("INSERT INTO claims VALUES ('new-claim')")
        writer.execute("INSERT INTO relations VALUES ('edge-2', 'root')")


def counts(connection: sqlite3.Connection) -> tuple[int, int]:
    claims = connection.execute("SELECT count(*) FROM claims").fetchone()[0]
    relations = connection.execute("SELECT count(*) FROM relations").fetchone()[0]
    return claims, relations


def independent_reads(path: Path) -> tuple[tuple[int, int], tuple[int, int]]:
    first = connect(path)
    before = counts(first)
    first.close()
    writer_commit(path)
    second = connect(path)
    after = counts(second)
    second.close()
    return before, after


def one_snapshot(path: Path) -> tuple[tuple[int, int], tuple[int, int]]:
    reader = connect(path)
    try:
        reader.execute("BEGIN")
        before = counts(reader)  # Establish the WAL read snapshot.
        writer_commit(path)      # A concurrent writer can commit in WAL mode.
        after = counts(reader)   # Still observes the same database snapshot.
        reader.commit()
        return before, after
    finally:
        reader.close()


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="humanity-os-snapshot-") as directory:
        path = Path(directory) / "reasoning.sqlite"
        seed(path)
        separate_before, separate_after = independent_reads(path)
        assert separate_before == (1, 1)
        assert separate_after == (2, 2)
        print(f"independent connections: {separate_before} -> {separate_after}")

    with tempfile.TemporaryDirectory(prefix="humanity-os-snapshot-") as directory:
        path = Path(directory) / "reasoning.sqlite"
        seed(path)
        snapshot_before, snapshot_after = one_snapshot(path)
        assert snapshot_before == (1, 1)
        assert snapshot_after == snapshot_before
        print(f"single read transaction: {snapshot_before} -> {snapshot_after}")

    print("PASS: one transaction prevents this cross-read snapshot drift")


if __name__ == "__main__":
    main()
