"""Failure-lifecycle probe for request-scoped SQLite read sessions.

Research-only: this is a SQLite semantics fixture, not a production adapter.
"""
from __future__ import annotations

import sqlite3
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def read_session(
    path: Path,
    connect: Callable[..., sqlite3.Connection] = sqlite3.connect,
) -> Iterator[sqlite3.Connection]:
    """Own one query-only snapshot and preserve primary failures on cleanup."""
    connection = connect(path, timeout=2)
    try:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        # BEGIN is deferred; this SELECT, not BEGIN, pins the WAL snapshot.
        connection.execute("SELECT value FROM state WHERE id = 1").fetchone()
        yield connection
    except BaseException as primary:
        try:
            if connection.in_transaction:
                connection.rollback()
        except BaseException as cleanup_error:  # noqa: BLE001 -- cleanup must not mask cancellation/SystemExit.
            primary.add_note(f"read-session rollback failed: {cleanup_error!r}")
        try:
            connection.close()
        except BaseException as cleanup_error:  # noqa: BLE001 -- preserve the active primary exception.
            primary.add_note(f"read-session close failed: {cleanup_error!r}")
        raise
    else:
        cleanup_error: BaseException | None = None
        try:
            if connection.in_transaction:
                connection.rollback()
        except BaseException as error:  # noqa: BLE001 -- still close on cancellation/SystemExit.
            cleanup_error = error
        try:
            connection.close()
        except BaseException as error:  # noqa: BLE001 -- preserve the first cleanup failure.
            if cleanup_error is None:
                raise
            cleanup_error.add_note(f"read-session close failed: {error!r}")
        if cleanup_error is not None:
            raise cleanup_error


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

        # An application exception stays primary even if rollback also fails.
        class RollbackFailingConnection:
            def __init__(self, wrapped: sqlite3.Connection) -> None:
                self.wrapped = wrapped
                self.closed = False

            @property
            def in_transaction(self) -> bool:
                return self.wrapped.in_transaction

            def execute(self, *args: object, **kwargs: object) -> sqlite3.Cursor:
                return self.wrapped.execute(*args, **kwargs)

            def rollback(self) -> None:
                raise OSError("injected rollback failure")

            def close(self) -> None:
                self.closed = True
                self.wrapped.close()

        faulty: RollbackFailingConnection | None = None

        def connect_with_rollback_failure(
            database: str | Path, *, timeout: float
        ) -> sqlite3.Connection:
            nonlocal faulty
            faulty = RollbackFailingConnection(
                sqlite3.connect(database, timeout=timeout)
            )
            return faulty  # type: ignore[return-value]

        try:
            with read_session(path, connect=connect_with_rollback_failure):
                raise RuntimeError("injected read-phase failure")
        except RuntimeError as exc:
            assert str(exc) == "injected read-phase failure"
            assert any("injected rollback failure" in note for note in exc.__notes__)
        else:
            raise AssertionError("application exception was swallowed")
        assert faulty is not None and faulty.closed

        # Both cleanup operations may fail; neither may replace the active error.
        class DoubleCleanupFailingConnection(RollbackFailingConnection):
            def close(self) -> None:
                self.closed = True
                self.wrapped.close()
                raise OSError("injected close failure")

        doubly_faulty: DoubleCleanupFailingConnection | None = None

        def connect_with_double_cleanup_failure(
            database: str | Path, *, timeout: float
        ) -> sqlite3.Connection:
            nonlocal doubly_faulty
            doubly_faulty = DoubleCleanupFailingConnection(
                sqlite3.connect(database, timeout=timeout)
            )
            return doubly_faulty  # type: ignore[return-value]

        try:
            with read_session(path, connect=connect_with_double_cleanup_failure):
                raise LookupError("primary read failure")
        except LookupError as exc:
            assert str(exc) == "primary read failure"
            assert any("injected rollback failure" in note for note in exc.__notes__)
            assert any("injected close failure" in note for note in exc.__notes__)
        else:
            raise AssertionError("cleanup failures replaced the primary exception")
        assert doubly_faulty is not None and doubly_faulty.closed

        # On normal exit, preserve rollback as primary and annotate close failure.
        normal_exit_faulty: DoubleCleanupFailingConnection | None = None

        def connect_for_normal_exit_failure(
            database: str | Path, *, timeout: float
        ) -> sqlite3.Connection:
            nonlocal normal_exit_faulty
            normal_exit_faulty = DoubleCleanupFailingConnection(
                sqlite3.connect(database, timeout=timeout)
            )
            return normal_exit_faulty  # type: ignore[return-value]

        try:
            with read_session(path, connect=connect_for_normal_exit_failure):
                pass
        except OSError as exc:
            assert str(exc) == "injected rollback failure"
            assert any("injected close failure" in note for note in exc.__notes__)
        else:
            raise AssertionError("normal-exit cleanup failures were swallowed")
        assert normal_exit_faulty is not None and normal_exit_faulty.closed

        # Session acquisition failures must fail closed and release any opened handle.
        class SetupFailingConnection:
            def __init__(self, wrapped: sqlite3.Connection, failing_sql: str) -> None:
                self.wrapped = wrapped
                self.failing_sql = failing_sql
                self.closed = False
                self.attempted: list[str] = []

            @property
            def in_transaction(self) -> bool:
                return self.wrapped.in_transaction

            def execute(self, sql: str, *args: object, **kwargs: object) -> sqlite3.Cursor:
                self.attempted.append(sql)
                if sql == self.failing_sql:
                    raise RuntimeError(f"injected setup failure: {sql}")
                return self.wrapped.execute(sql, *args, **kwargs)

            def rollback(self) -> None:
                self.wrapped.rollback()

            def close(self) -> None:
                self.closed = True
                self.wrapped.close()

        for failing_sql, expected_attempts in (
            ("PRAGMA query_only = ON", ["PRAGMA query_only = ON"]),
            ("BEGIN", ["PRAGMA query_only = ON", "BEGIN"]),
            (
                "SELECT value FROM state WHERE id = 1",
                [
                    "PRAGMA query_only = ON",
                    "BEGIN",
                    "SELECT value FROM state WHERE id = 1",
                ],
            ),
        ):
            setup_fault: SetupFailingConnection | None = None
            factory_calls = 0

            def connect_with_setup_failure(
                database: str | Path, *, timeout: float
            ) -> sqlite3.Connection:
                nonlocal setup_fault, factory_calls
                factory_calls += 1
                setup_fault = SetupFailingConnection(
                    sqlite3.connect(database, timeout=timeout), failing_sql
                )
                return setup_fault  # type: ignore[return-value]

            try:
                with read_session(path, connect=connect_with_setup_failure):
                    raise AssertionError("failed setup unexpectedly yielded a session")
            except RuntimeError as exc:
                assert str(exc) == f"injected setup failure: {failing_sql}"
            else:
                raise AssertionError(f"setup failure was swallowed: {failing_sql}")
            assert factory_calls == 1, "setup failure must not retry/fallback to another connection"
            assert setup_fault is not None and setup_fault.closed
            assert setup_fault.attempted == expected_attempts

        # A connection factory failure propagates unchanged and does not retry.
        open_calls = 0
        open_error = OSError("injected connection-open failure")

        def fail_to_open(
            database: str | Path, *, timeout: float
        ) -> sqlite3.Connection:
            nonlocal open_calls
            open_calls += 1
            raise open_error

        try:
            with read_session(path, connect=fail_to_open):
                raise AssertionError("failed connection open unexpectedly yielded a session")
        except OSError as exc:
            assert exc is open_error
        else:
            raise AssertionError("connection-open failure was swallowed")
        assert open_calls == 1, "connection-open failure must not retry/fallback"

        check = sqlite3.connect(path)
        assert check.execute(
            "SELECT value FROM state WHERE id=1"
        ).fetchone()[0] == 2
        check.close()

    print(
        "PASS: snapshot stability, query-only rejection, exception preservation, "
        "primary-exception and normal-exit cleanup precedence, and close"
    )


if __name__ == "__main__":
    main()
