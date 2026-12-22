"""Research probe for cleanup precedence when the initial read fails."""

from __future__ import annotations

import sqlite3
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def read_session(
    path: Path,
    connect: Callable[..., sqlite3.Connection],
) -> Iterator[sqlite3.Connection]:
    connection = connect(path)
    try:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        connection.execute("SELECT value FROM state WHERE id = 1").fetchone()
        yield connection
    except BaseException as primary:
        try:
            if connection.in_transaction:
                connection.rollback()
        except BaseException as error:  # noqa: BLE001 -- preserve the active failure.
            primary.add_note(f"rollback failed: {error!r}")
        try:
            connection.close()
        except BaseException as error:  # noqa: BLE001 -- preserve the active failure.
            primary.add_note(f"close failed: {error!r}")
        raise
    else:
        connection.close()


class FirstReadAndCleanupFailingConnection:
    """Inject a first-read error plus failures from both cleanup operations."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection
        self.closed = False

    @property
    def in_transaction(self) -> bool:
        return self.connection.in_transaction

    def execute(self, sql: str) -> sqlite3.Cursor:
        if sql.startswith("SELECT"):
            raise LookupError("injected first-SELECT failure")
        return self.connection.execute(sql)

    def rollback(self) -> None:
        raise OSError("injected rollback failure")

    def close(self) -> None:
        self.closed = True
        self.connection.close()
        raise OSError("injected close failure")


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="hos-read-setup-cleanup-") as directory:
        path = Path(directory) / "state.sqlite3"
        setup = sqlite3.connect(path)
        setup.execute(
            "CREATE TABLE state (id INTEGER PRIMARY KEY, value INTEGER NOT NULL)"
        )
        setup.execute("INSERT INTO state VALUES (1, 1)")
        setup.commit()
        setup.close()

        faulty: FirstReadAndCleanupFailingConnection | None = None

        def connect(database: Path) -> sqlite3.Connection:
            nonlocal faulty
            faulty = FirstReadAndCleanupFailingConnection(sqlite3.connect(database))
            return faulty  # type: ignore[return-value]

        try:
            with read_session(path, connect):
                raise AssertionError("failed initial read unexpectedly yielded a session")
        except LookupError as error:
            assert str(error) == "injected first-SELECT failure"
            assert any("injected rollback failure" in note for note in error.__notes__)
            assert any("injected close failure" in note for note in error.__notes__)
        else:
            raise AssertionError("initial read failure was swallowed")

        assert faulty is not None and faulty.closed
        try:
            faulty.connection.execute("SELECT 1")
        except sqlite3.ProgrammingError:
            pass
        else:
            raise AssertionError("underlying SQLite connection remained open")

    print(
        "PASS: first-SELECT failure remains primary; rollback/close failures "
        "are annotated; underlying connection is closed"
    )


if __name__ == "__main__":
    main()
