"""Probe setup-error precedence when rollback and close also fail."""

from __future__ import annotations

import sqlite3
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def read_session(
    path: Path, connect: Callable[..., sqlite3.Connection]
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
        except BaseException as error:  # noqa: BLE001 -- preserve active failure.
            primary.add_note(f"rollback failed: {error!r}")
        try:
            connection.close()
        except BaseException as error:  # noqa: BLE001 -- preserve active failure.
            primary.add_note(f"close failed: {error!r}")
        raise
    else:
        connection.close()


class SetupAndCleanupFailingConnection:
    def __init__(
        self,
        connection: sqlite3.Connection,
        *,
        fail_sql: str,
        fail_rollback: bool,
    ) -> None:
        self.connection = connection
        self.fail_sql = fail_sql
        self.fail_rollback = fail_rollback
        self.closed = False
        self.attempted: list[str] = []

    @property
    def in_transaction(self) -> bool:
        return self.connection.in_transaction

    def execute(self, sql: str) -> sqlite3.Cursor:
        self.attempted.append(sql)
        if sql == self.fail_sql:
            if sql == "BEGIN":
                self.connection.execute(sql)
            raise RuntimeError(f"injected setup failure: {sql}")
        return self.connection.execute(sql)

    def rollback(self) -> None:
        if self.fail_rollback:
            raise OSError("injected rollback failure")
        self.connection.rollback()

    def close(self) -> None:
        self.closed = True
        self.connection.close()
        raise OSError("injected close failure")


def assert_closed(connection: SetupAndCleanupFailingConnection) -> None:
    assert connection.closed
    try:
        connection.connection.execute("SELECT 1")
    except sqlite3.ProgrammingError:
        return
    raise AssertionError("underlying SQLite handle remained open")


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="hos-setup-cleanup-") as directory:
        path = Path(directory) / "state.sqlite3"
        setup = sqlite3.connect(path)
        setup.execute(
            "CREATE TABLE state (id INTEGER PRIMARY KEY, value INTEGER NOT NULL)"
        )
        setup.execute("INSERT INTO state VALUES (1, 1)")
        setup.commit()
        setup.close()

        cases = (
            (
                "PRAGMA query_only = ON",
                ["PRAGMA query_only = ON"],
                False,
                ("injected close failure",),
            ),
            (
                "BEGIN",
                ["PRAGMA query_only = ON", "BEGIN"],
                True,
                ("injected rollback failure", "injected close failure"),
            ),
        )
        for failing_sql, expected_attempts, fail_rollback, cleanup_notes in cases:
            faulty: SetupAndCleanupFailingConnection | None = None

            def connect(database: Path) -> sqlite3.Connection:
                nonlocal faulty
                faulty = SetupAndCleanupFailingConnection(
                    sqlite3.connect(database),
                    fail_sql=failing_sql,
                    fail_rollback=fail_rollback,
                )
                return faulty  # type: ignore[return-value]

            try:
                with read_session(path, connect):
                    raise AssertionError("failed setup unexpectedly yielded a session")
            except RuntimeError as error:
                assert str(error) == f"injected setup failure: {failing_sql}"
                for expected_note in cleanup_notes:
                    assert any(expected_note in note for note in error.__notes__)
            else:
                raise AssertionError(f"setup failure was swallowed: {failing_sql}")

            assert faulty is not None
            assert faulty.attempted == expected_attempts
            assert_closed(faulty)

    print(
        "PASS: setup failure remains primary; applicable rollback/close failures "
        "are annotated; acquired SQLite handles are closed"
    )


if __name__ == "__main__":
    main()
