"""Research-only matrix for SQLite read-session cleanup exception precedence."""
from __future__ import annotations

import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


class BodyFailure(BaseException):
    """Sentinel for an exception already active in the caller's body."""


class FaultyConnection:
    def __init__(
        self,
        wrapped: sqlite3.Connection,
        *,
        rollback_error: BaseException | None = None,
        close_error: BaseException | None = None,
    ) -> None:
        self.wrapped = wrapped
        self.rollback_error = rollback_error
        self.close_error = close_error
        self.closed = False

    @property
    def in_transaction(self) -> bool:
        return self.wrapped.in_transaction

    def execute(self, sql: str) -> sqlite3.Cursor:
        return self.wrapped.execute(sql)

    def rollback(self) -> None:
        if self.rollback_error is not None:
            raise self.rollback_error
        self.wrapped.rollback()

    def close(self) -> None:
        self.wrapped.close()
        self.closed = True
        if self.close_error is not None:
            raise self.close_error


@contextmanager
def read_session(connection: FaultyConnection) -> Iterator[FaultyConnection]:
    """Minimal ownership model: body failure wins; otherwise first cleanup failure wins."""
    try:
        connection.execute("BEGIN")
        connection.execute("SELECT value FROM state WHERE id = 1").fetchone()
        yield connection
    except BaseException as primary:
        try:
            if connection.in_transaction:
                connection.rollback()
        except BaseException as cleanup_error:  # noqa: BLE001 -- preserve primary control flow.
            primary.add_note(f"rollback failed: {cleanup_error!r}")
        try:
            connection.close()
        except BaseException as cleanup_error:  # noqa: BLE001 -- preserve primary control flow.
            primary.add_note(f"close failed: {cleanup_error!r}")
        raise
    else:
        first_cleanup_error: BaseException | None = None
        try:
            if connection.in_transaction:
                connection.rollback()
        except BaseException as cleanup_error:  # noqa: BLE001 -- retain first cleanup failure.
            first_cleanup_error = cleanup_error
        try:
            connection.close()
        except BaseException as cleanup_error:  # noqa: BLE001 -- retain first cleanup failure.
            if first_cleanup_error is None:
                first_cleanup_error = cleanup_error
            else:
                first_cleanup_error.add_note(f"close failed: {cleanup_error!r}")
        if first_cleanup_error is not None:
            raise first_cleanup_error


def run_case(
    *,
    body_error: BaseException | None,
    rollback_error: BaseException | None,
    close_error: BaseException | None,
) -> tuple[BaseException | None, FaultyConnection]:
    with tempfile.TemporaryDirectory(prefix="hos-cleanup-matrix-") as directory:
        path = Path(directory) / "state.sqlite3"
        setup = sqlite3.connect(path)
        setup.execute("CREATE TABLE state (id INTEGER PRIMARY KEY, value INTEGER NOT NULL)")
        setup.execute("INSERT INTO state VALUES (1, 7)")
        setup.commit()
        setup.close()

        wrapped = sqlite3.connect(path)
        connection = FaultyConnection(
            wrapped, rollback_error=rollback_error, close_error=close_error
        )
        observed: BaseException | None = None
        try:
            with read_session(connection):
                if body_error is not None:
                    raise body_error
        except BaseException as error:
            observed = error
        assert connection.closed, "owned SQLite handle must be physically closed"
        try:
            wrapped.execute("SELECT 1")
        except sqlite3.ProgrammingError:
            pass
        else:
            raise AssertionError("underlying SQLite handle remained usable")
        return observed, connection


def expect_notes(error: BaseException, expected: list[str]) -> None:
    assert getattr(error, "__notes__", []) == expected, (
        f"unexpected cleanup notes: {getattr(error, '__notes__', [])!r}"
    )


def main() -> None:
    # Normal exit: rollback is first cleanup failure; close is still attempted.
    rollback = OSError("rollback")
    close = SystemExit("close")
    observed, _ = run_case(body_error=None, rollback_error=rollback, close_error=close)
    assert observed is rollback, "first cleanup failure must remain primary"
    expect_notes(observed, ["close failed: SystemExit('close')"])

    # Normal exit: close is primary when rollback succeeds.
    close = SystemExit("close-only")
    observed, _ = run_case(body_error=None, rollback_error=None, close_error=close)
    assert observed is close, "close failure must surface when rollback succeeds"
    expect_notes(observed, [])

    # Exceptional exit: caller's exact exception remains primary over both cleanups.
    body = BodyFailure("body")
    rollback = KeyboardInterrupt("rollback")
    close = SystemExit("close")
    observed, _ = run_case(body_error=body, rollback_error=rollback, close_error=close)
    assert observed is body, "cleanup replaced the caller's original exception"
    expect_notes(
        observed,
        [
            "rollback failed: KeyboardInterrupt('rollback')",
            "close failed: SystemExit('close')",
        ],
    )

    # Exceptional exit: either cleanup may fail independently without replacing body error.
    body = BodyFailure("body-rollback-only")
    rollback = KeyboardInterrupt("rollback-only")
    observed, _ = run_case(body_error=body, rollback_error=rollback, close_error=None)
    assert observed is body
    expect_notes(observed, ["rollback failed: KeyboardInterrupt('rollback-only')"])

    body = BodyFailure("body-close-only")
    close = SystemExit("close-only")
    observed, _ = run_case(body_error=body, rollback_error=None, close_error=close)
    assert observed is body
    expect_notes(observed, ["close failed: SystemExit('close-only')"])

    # Clean exit with clean cleanup has no surfaced exception.
    observed, _ = run_case(body_error=None, rollback_error=None, close_error=None)
    assert observed is None

    print("PASS: cleanup precedence matrix; first failure retained; all handles closed")


if __name__ == "__main__":
    main()
