"""Tests for whole-transaction retry after SQLite WAL snapshot invalidation."""
from __future__ import annotations

import sqlite3

import pytest

from research_prototypes.sqlite_transaction_restart import (
    is_retryable_snapshot_error,
    run_transaction_with_snapshot_retry,
)


class CodedOperationalError(sqlite3.OperationalError):
    def __init__(self, code: int, name: str) -> None:
        super().__init__("simulated SQLite result")
        self.sqlite_errorcode = code
        self.sqlite_errorname = name


class FakeConnection:
    def __init__(self) -> None:
        self.in_transaction = False
        self.rollbacks = 0
        self.commits = 0

    def execute(self, sql: str) -> object:
        assert sql == "BEGIN"
        assert not self.in_transaction
        self.in_transaction = True
        return object()

    def commit(self) -> None:
        assert self.in_transaction
        self.in_transaction = False
        self.commits += 1

    def rollback(self) -> None:
        assert self.in_transaction
        self.in_transaction = False
        self.rollbacks += 1


def test_only_exact_busy_snapshot_is_retryable() -> None:
    assert is_retryable_snapshot_error(
        CodedOperationalError(517, "SQLITE_BUSY_SNAPSHOT")
    )
    assert not is_retryable_snapshot_error(
        CodedOperationalError(sqlite3.SQLITE_BUSY, "SQLITE_BUSY")
    )
    assert not is_retryable_snapshot_error(
        CodedOperationalError(sqlite3.SQLITE_LOCKED, "SQLITE_LOCKED")
    )
    assert not is_retryable_snapshot_error(
        sqlite3.OperationalError("database is locked")
    )


def test_snapshot_failure_rolls_back_and_replays_entire_callback() -> None:
    connection = FakeConnection()
    calls = 0

    def operation(_: FakeConnection) -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise CodedOperationalError(517, "SQLITE_BUSY_SNAPSHOT")
        return "fresh-read-result"

    result, attempts = run_transaction_with_snapshot_retry(
        connection, operation, sleep=lambda _: None
    )

    assert result == "fresh-read-result"
    assert attempts == 2
    assert calls == 2
    assert connection.rollbacks == 1
    assert connection.commits == 1
    assert not connection.in_transaction


def test_busy_admission_and_other_errors_are_not_retried() -> None:
    connection = FakeConnection()
    error = CodedOperationalError(sqlite3.SQLITE_BUSY, "SQLITE_BUSY")

    def operation(_: FakeConnection) -> None:
        raise error

    with pytest.raises(CodedOperationalError) as caught:
        run_transaction_with_snapshot_retry(
            connection, operation, sleep=lambda _: None
        )

    assert caught.value is error
    assert connection.rollbacks == 1
    assert not connection.in_transaction


def test_retry_stops_at_attempt_limit() -> None:
    connection = FakeConnection()
    calls = 0

    def operation(_: FakeConnection) -> None:
        nonlocal calls
        calls += 1
        raise CodedOperationalError(517, "SQLITE_BUSY_SNAPSHOT")

    with pytest.raises(CodedOperationalError):
        run_transaction_with_snapshot_retry(
            connection, operation, max_attempts=2, sleep=lambda _: None
        )

    assert calls == 2
    assert connection.rollbacks == 2
    assert connection.commits == 0


def test_retry_stops_when_deadline_expires() -> None:
    connection = FakeConnection()
    now = [0.0]
    calls = 0

    def operation(_: FakeConnection) -> None:
        nonlocal calls
        calls += 1
        raise CodedOperationalError(517, "SQLITE_BUSY_SNAPSHOT")

    def sleep(delay: float) -> None:
        now[0] += delay

    with pytest.raises(CodedOperationalError):
        run_transaction_with_snapshot_retry(
            connection,
            operation,
            max_attempts=5,
            deadline_seconds=0.01,
            base_delay_seconds=0.02,
            max_delay_seconds=0.02,
            sleep=sleep,
            monotonic=lambda: now[0],
        )

    assert calls == 1
    assert connection.rollbacks == 1


def test_connection_must_be_idle_and_callback_must_not_commit() -> None:
    connection = FakeConnection()
    connection.in_transaction = True
    with pytest.raises(ValueError, match="outside a transaction"):
        run_transaction_with_snapshot_retry(connection, lambda _: None)

    connection.in_transaction = False
    with pytest.raises(RuntimeError, match="must not end"):
        run_transaction_with_snapshot_retry(
            connection, lambda conn: conn.commit(), sleep=lambda _: None
        )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_attempts": 0},
        {"max_attempts": True},
        {"deadline_seconds": -1},
        {"deadline_seconds": float("inf")},
        {"deadline_seconds": 10**1000},
        {"base_delay_seconds": True},
        {"base_delay_seconds": 0.2, "max_delay_seconds": 0.1},
    ],
)
def test_invalid_retry_policy_is_rejected(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        run_transaction_with_snapshot_retry(FakeConnection(), lambda _: None, **kwargs)


def test_real_wal_snapshot_is_rolled_back_and_recomputed(tmp_path) -> None:
    database = tmp_path / "snapshot-restart.sqlite"
    writer = sqlite3.connect(database, timeout=0)
    reader = sqlite3.connect(database, timeout=0)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("CREATE TABLE counter (value INTEGER NOT NULL)")
    writer.execute("INSERT INTO counter VALUES (0)")
    writer.commit()
    calls: list[int] = []

    def operation(connection: sqlite3.Connection) -> int:
        observed = connection.execute("SELECT value FROM counter").fetchone()[0]
        calls.append(observed)
        if len(calls) == 1:
            writer.execute("UPDATE counter SET value = value + 1")
            writer.commit()
        connection.execute("UPDATE counter SET value = value + 1")
        return observed + 1

    try:
        result, attempts = run_transaction_with_snapshot_retry(
            reader,
            operation,
            max_attempts=3,
            deadline_seconds=1.0,
            base_delay_seconds=0,
            max_delay_seconds=0,
        )
        final_value = writer.execute("SELECT value FROM counter").fetchone()[0]
        assert attempts == 2
        assert calls == [0, 1]
        assert result == 2
        assert final_value == 2
    finally:
        if reader.in_transaction:
            reader.rollback()
        if writer.in_transaction:
            writer.rollback()
        reader.close()
        writer.close()
