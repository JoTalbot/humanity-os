"""Failure-lifecycle probe for request-scoped SQLite read sessions.

Research-only: this is a SQLite semantics fixture, not a production adapter.
"""
from __future__ import annotations

import sqlite3
import tempfile
from contextlib import contextmanager
from pathlib import Path
from collections.abc import Iterator


@contextmanager
def read_session(path: Path) -> Iterator[sqlite3.Connection]:
    """Own one query-only snapshot and always roll it back and close it."""
    connection = sqlite3.connect(path, timeout=2)
    try:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        # BEGIN is deferred; this SELECT, not BEGIN, pins the WAL snapshot.
        connection.execute("SELECT value FROM state WHERE id = 1").fetchone()
        yield connection
    finally:
        try:
            if connection.in_transaction:
                connection.rollback()
        finally:
            connection.close()


def expect_closed(connection: sqlite3.Connection) -> None:
    try:
        connection.execute("SELECT 1")
    except sqlite3.ProgrammingError:
        return
    raise AssertionError("read session connection remained usable after exit")


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="hos-read-lifecycle-") as directory:
        path = Path(directory) / "state.sqlite3"
        setup = sqlite3.connect(path)
        setup.execute("PRAGMA journal_mode=WAL")
        setup.execute(
            "CREATE TABLE state (id INTEGER PRIMARY KEY, value INTEGER NOT NULL)"
        )
        setup.execute("INSERT INTO state VALUES (1, 1)")
        setup.commit()
        setup.close()

        # Success: a pinned reader sees generation 1 while a writer commits 2.
        with read_session(path) as reader:
            assert reader.execute(
                "SELECT value FROM state WHERE id=1"
            ).fetchone()[0] == 1
            writer = sqlite3.connect(path, timeout=2)
            writer.execute("UPDATE state SET value=2 WHERE id=1")
            writer.commit()
            writer.close()
            assert reader.execute(
                "SELECT value FROM state WHERE id=1"
            ).fetchone()[0] == 1
            held = reader
        expect_closed(held)

        fresh = sqlite3.connect(path)
        assert fresh.execute(
            "SELECT value FROM state WHERE id=1"
        ).fetchone()[0] == 2
        fresh.close()

        # query_only rejects writes; the failed read phase still closes.
        try:
            with read_session(path) as reader:
                reader.execute("UPDATE state SET value=3 WHERE id=1")
        except sqlite3.OperationalError as exc:
            assert "readonly" in str(exc).lower() or "read-only" in str(exc).lower()
            held = reader
        else:
            raise AssertionError("query_only accepted a write")
        expect_closed(held)

        # Any application exception propagates after rollback and close.
        try:
            with read_session(path) as reader:
                held = reader
                raise RuntimeError("injected read-phase failure")
        except RuntimeError as exc:
            assert str(exc) == "injected read-phase failure"
        else:
            raise AssertionError("injected exception was swallowed")
        expect_closed(held)

        check = sqlite3.connect(path)
        assert check.execute(
            "SELECT value FROM state WHERE id=1"
        ).fetchone()[0] == 2
        check.close()

    print("PASS: snapshot stability, query-only rejection, exception cleanup, and close")


if __name__ == "__main__":
    main()
