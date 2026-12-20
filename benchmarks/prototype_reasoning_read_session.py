"""Executable SQLite read-session snapshot prototype.

This is a database-semantics experiment, not a production store adapter.
Run with: python benchmarks/prototype_reasoning_read_session.py
"""
from __future__ import annotations

import sqlite3
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


@contextmanager
def read_session(database: str | Path) -> Iterator[sqlite3.Connection]:
    """Yield one connection with an explicit, caller-owned read transaction."""
    connection = sqlite3.connect(str(database), timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        yield connection
    except BaseException:
        connection.rollback()
        raise
    else:
        connection.rollback()  # A read session must never commit writes.
    finally:
        connection.close()


def create_fixture(path: Path) -> None:
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript(
            """
            CREATE TABLE claims (id TEXT PRIMARY KEY);
            CREATE TABLE relations (id TEXT PRIMARY KEY, source_id TEXT NOT NULL);
            INSERT INTO claims VALUES ('root');
            """
        )


def verify_mixed_snapshots(path: Path) -> None:
    # The existing connection-per-read pattern can combine two valid states.
    with sqlite3.connect(path) as first_read:
        claim_count = first_read.execute("SELECT count(*) FROM claims").fetchone()[0]
    with sqlite3.connect(path) as writer:
        writer.execute("INSERT INTO relations VALUES ('edge-1', 'root')")
        writer.commit()
    with sqlite3.connect(path) as second_read:
        relation_count = second_read.execute("SELECT count(*) FROM relations").fetchone()[0]
    assert (claim_count, relation_count) == (1, 1)

    # A shared read transaction keeps the later phase on the earlier snapshot.
    with read_session(path) as reader:
        session_claim_count = reader.execute("SELECT count(*) FROM claims").fetchone()[0]
        with sqlite3.connect(path) as writer:
            writer.execute("INSERT INTO relations VALUES ('edge-2', 'root')")
            writer.commit()
        session_relation_count = reader.execute(
            "SELECT count(*) FROM relations"
        ).fetchone()[0]
        assert (session_claim_count, session_relation_count) == (1, 1)

    # A new session sees the committed writer change.
    with read_session(path) as fresh:
        assert fresh.execute("SELECT count(*) FROM relations").fetchone()[0] == 2

    # query_only is an API-level guard against accidental writes on the reader.
    try:
        with read_session(path) as reader:
            reader.execute("INSERT INTO claims VALUES ('forbidden')")
    except sqlite3.OperationalError as error:
        assert "readonly" in str(error).lower()
    else:
        raise AssertionError("read_session unexpectedly allowed a write")

    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT count(*) FROM claims").fetchone()[0] == 1


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="humanity-read-session-") as directory:
        path = Path(directory) / "snapshot.sqlite3"
        create_fixture(path)
        verify_mixed_snapshots(path)
    print("PASS: independent reads can mix snapshots; shared read session is stable")


if __name__ == "__main__":
    main()
