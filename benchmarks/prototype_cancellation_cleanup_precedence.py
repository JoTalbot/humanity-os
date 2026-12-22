"""Research-only cancellation/cleanup precedence probe for SQLite read sessions."""
from __future__ import annotations

import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


class InjectedCancellation(BaseException):
    """Cancellation-like primary control-flow exception."""


class FaultyConnection:
    def __init__(self, wrapped: sqlite3.Connection) -> None:
        self.wrapped = wrapped
        self.closed = False

    @property
    def in_transaction(self) -> bool:
        return self.wrapped.in_transaction

    def execute(self, sql: str) -> sqlite3.Cursor:
        return self.wrapped.execute(sql)

    def rollback(self) -> None:
        raise KeyboardInterrupt("injected rollback cleanup failure")

    def close(self) -> None:
        self.wrapped.close()
        self.closed = True
        raise SystemExit("injected close cleanup failure")


@contextmanager
def read_session(connection: FaultyConnection) -> Iterator[FaultyConnection]:
    """Minimal ownership model matching the research read-session contract."""
    try:
        connection.execute("BEGIN")
        connection.execute("SELECT value FROM state WHERE id = 1").fetchone()
        yield connection
    except BaseException as primary:
        try:
            if connection.in_transaction:
                connection.rollback()
        except BaseException as cleanup_error:  # noqa: BLE001 -- preserve cancellation.
            primary.add_note(f"rollback failed: {cleanup_error!r}")
        try:
            connection.close()
        except BaseException as cleanup_error:  # noqa: BLE001 -- preserve cancellation.
            primary.add_note(f"close failed: {cleanup_error!r}")
        raise


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="hos-cancel-cleanup-") as directory:
        path = Path(directory) / "state.sqlite3"
        setup = sqlite3.connect(path)
        setup.execute("CREATE TABLE state (id INTEGER PRIMARY KEY, value INTEGER NOT NULL)")
        setup.execute("INSERT INTO state VALUES (1, 7)")
        setup.commit()
        setup.close()

        underlying = sqlite3.connect(path)
        faulty = FaultyConnection(underlying)
        cancellation = InjectedCancellation("request cancelled")
        try:
            with read_session(faulty):
                raise cancellation
        except InjectedCancellation as observed:
            assert observed is cancellation, "cleanup replaced the original cancellation object"
            assert str(observed) == "request cancelled"
            assert observed.__notes__ == [
                "rollback failed: KeyboardInterrupt('injected rollback cleanup failure')",
                "close failed: SystemExit('injected close cleanup failure')",
            ]
        else:
            raise AssertionError("cancellation was swallowed")

        assert faulty.closed, "close must reach the underlying SQLite handle"
        try:
            underlying.execute("SELECT 1")
        except sqlite3.ProgrammingError:
            pass
        else:
            raise AssertionError("underlying SQLite handle remained usable")

    print("PASS: cancellation identity preserved; rollback/close BaseExceptions annotated; handle closed")


if __name__ == "__main__":
    main()
