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


def commit_graph_update(path: Path) -> None:
    # Model one append-only graph update that changes both logical read sets.
    with sqlite3.connect(path, timeout=10) as writer:
        writer.execute("INSERT INTO claims VALUES ('new-claim')")
        writer.execute("INSERT INTO relations VALUES ('edge-1', 'root')")
        writer.commit()


def verify_mixed_snapshots(path: Path) -> None:
    # Model separate store methods: claims and relations open different connections.
    with sqlite3.connect(path) as claim_read:
        claim_count = claim_read.execute("SELECT count(*) FROM claims").fetchone()[0]
    commit_graph_update(path)
    with sqlite3.connect(path) as relation_read:
        relation_count = relation_read.execute(
            "SELECT count(*) FROM relations"
        ).fetchone()[0]
    assert (claim_count, relation_count) == (1, 1)
    # Neither committed state ever contained this combination:
    # before writer=(1 claim, 0 relations); after writer=(2 claims, 1 relation).

    # A shared read transaction sees the pre-write state in every phase.
    with read_session(path) as reader:
        session_claim_count = reader.execute(
            "SELECT count(*) FROM claims"
        ).fetchone()[0]
        commit_graph_update(path)
        session_relation_count = reader.execute(
            "SELECT count(*) FROM relations"
        ).fetchone()[0]
        assert (session_claim_count, session_relation_count) == (2, 1)

    # A new session sees the next complete state.
    with read_session(path) as fresh:
        fresh_state = (
            fresh.execute("SELECT count(*) FROM claims").fetchone()[0],
            fresh.execute("SELECT count(*) FROM relations").fetchone()[0],
        )
    assert fresh_state == (3, 2)

    # query_only is an API-level guard against accidental writes on the reader.
    try:
        with read_session(path) as reader:
            reader.execute("INSERT INTO claims VALUES ('forbidden')")
    except sqlite3.OperationalError as error:
        assert "readonly" in str(error).lower()
    else:
        raise AssertionError("read_session unexpectedly allowed a write")

    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT count(*) FROM claims").fetchone()[0] == 3


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="humanity-read-session-") as directory:
        path = Path(directory) / "snapshot.sqlite3"
        create_fixture(path)
        verify_mixed_snapshots(path)
    print("PASS: independent store reads can mix committed states; shared read session is stable")


if __name__ == "__main__":
    main()
