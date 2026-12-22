"""Research-only failure matrix for SQLite read-session acquisition and use.

This fixture validates exception propagation and resource ownership. It is not a
production adapter, concurrency benchmark, or ReasoningEngine integration.
"""
from __future__ import annotations

import sqlite3
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path


class InjectedCancellation(BaseException):
    """Stand-in for cancellation/SystemExit-like control flow."""


class ConnectionProbe:
    def __init__(
        self,
        connection: sqlite3.Connection,
        *,
        fail_read: bool = False,
    ) -> None:
        self.connection = connection
        self.fail_read = fail_read
        self.closed = False
        self.rollback_calls = 0

    @property
    def in_transaction(self) -> bool:
        return self.connection.in_transaction

    def execute(self, sql: str) -> sqlite3.Cursor:
        if self.fail_read and sql.startswith("SELECT"):
            raise OSError("injected first-read failure")
        return self.connection.execute(sql)

    def rollback(self) -> None:
        self.rollback_calls += 1
        self.connection.rollback()

    def close(self) -> None:
        self.closed = True
        self.connection.close()


@contextmanager
def read_session(
    path: Path,
    connect: Callable[..., ConnectionProbe] = lambda path, **kwargs: ConnectionProbe(
        sqlite3.connect(path, **kwargs)
    ),
) -> Iterator[ConnectionProbe]:
    """Acquire, pin, and always release one query-only SQLite snapshot."""
    connection = connect(path, timeout=2)
    try:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        connection.execute("SELECT value FROM state WHERE id = 1").fetchone()
        yield connection
    except BaseException as primary:
        try:
            if connection.in_transaction:
                connection.rollback()
        except BaseException as error:  # noqa: BLE001 -- preserve cancellation/primary failure.
            primary.add_note(f"rollback failed: {error!r}")
        try:
            connection.close()
        except BaseException as error:  # noqa: BLE001 -- preserve active primary failure.
            primary.add_note(f"close failed: {error!r}")
        raise
    else:
        cleanup_error: BaseException | None = None
        try:
            if connection.in_transaction:
                connection.rollback()
        except BaseException as error:  # noqa: BLE001 -- still attempt close.
            cleanup_error = error
        try:
            connection.close()
        except BaseException as error:  # noqa: BLE001 -- preserve first cleanup failure.
            if cleanup_error is None:
                raise
            cleanup_error.add_note(f"close failed: {error!r}")
        if cleanup_error is not None:
            raise cleanup_error


def assert_closed(connection: ConnectionProbe) -> None:
    assert connection.closed
    try:
        connection.execute("SELECT 1")
    except sqlite3.ProgrammingError:
        return
    raise AssertionError("connection remained usable after session exit")


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="hos-read-failure-matrix-") as directory:
        path = Path(directory) / "state.sqlite3"
        setup = sqlite3.connect(path)
        setup.execute("CREATE TABLE state (id INTEGER PRIMARY KEY, value INTEGER NOT NULL)")
        setup.execute("INSERT INTO state VALUES (1, 7)")
        setup.commit()
        setup.close()

        # Acquisition failure: no connection exists, so no cleanup is attempted.
        open_error = OSError("injected open failure")

        def fail_open(database: str | Path, **kwargs: object) -> ConnectionProbe:
            raise open_error

        try:
            with read_session(path, connect=fail_open):
                raise AssertionError("unreachable")
        except OSError as error:
            assert error is open_error

        # First read failure: the newly opened connection is still released.
        read_probe: ConnectionProbe | None = None

        def fail_first_read(database: str | Path, **kwargs: object) -> ConnectionProbe:
            nonlocal read_probe
            read_probe = ConnectionProbe(sqlite3.connect(database, **kwargs), fail_read=True)
            return read_probe

        try:
            with read_session(path, connect=fail_first_read):
                raise AssertionError("unreachable")
        except OSError as error:
            assert str(error) == "injected first-read failure"
        assert read_probe is not None
        assert_closed(read_probe)

        # Cancellation-like BaseException remains primary and still releases ownership.
        cancel_probe: ConnectionProbe | None = None

        def track_cancel(database: str | Path, **kwargs: object) -> ConnectionProbe:
            nonlocal cancel_probe
            cancel_probe = ConnectionProbe(sqlite3.connect(database, **kwargs))
            return cancel_probe

        try:
            with read_session(path, connect=track_cancel):
                raise InjectedCancellation("injected cancellation")
        except InjectedCancellation as error:
            assert str(error) == "injected cancellation"
        else:
            raise AssertionError("cancellation was swallowed")
        assert cancel_probe is not None
        assert_closed(cancel_probe)

        # A normal session rolls back its read transaction and closes exactly once.
        normal_probe: ConnectionProbe | None = None

        def track_normal(database: str | Path, **kwargs: object) -> ConnectionProbe:
            nonlocal normal_probe
            normal_probe = ConnectionProbe(sqlite3.connect(database, **kwargs))
            return normal_probe

        with read_session(path, connect=track_normal) as reader:
            assert reader.execute("SELECT value FROM state WHERE id = 1").fetchone()[0] == 7
        assert normal_probe is not None
        assert normal_probe.rollback_calls == 1
        assert_closed(normal_probe)

    print("PASS: open failure, first-read failure, cancellation propagation, rollback, and close")


if __name__ == "__main__":
    main()
