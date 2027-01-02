"""Tests for the research-only SQLite writer-admission retry prototype."""
from __future__ import annotations

import sqlite3
import threading

import pytest

from research_prototypes.sqlite_busy_admission import (
    begin_immediate_with_retry,
    is_retryable_writer_admission_error,
)


class CodedOperationalError(sqlite3.OperationalError):
    def __init__(self, code: int, name: str) -> None:
        super().__init__("simulated SQLite lock result")
        self.sqlite_errorcode = code
        self.sqlite_errorname = name


class SequenceConnection:
    def __init__(self, outcomes: list[BaseException | None]) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0

    def execute(self, sql: str) -> object:
        assert sql == "BEGIN IMMEDIATE"
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if outcome is not None:
            raise outcome
        return object()


def test_only_exact_busy_admission_error_is_retryable() -> None:
    assert is_retryable_writer_admission_error(
        CodedOperationalError(sqlite3.SQLITE_BUSY, "SQLITE_BUSY")
    )
    assert not is_retryable_writer_admission_error(
        CodedOperationalError(517, "SQLITE_BUSY_SNAPSHOT")
    )
    assert not is_retryable_writer_admission_error(
        CodedOperationalError(sqlite3.SQLITE_LOCKED, "SQLITE_LOCKED")
    )
    assert not is_retryable_writer_admission_error(
        sqlite3.OperationalError("database is locked")
    )


def test_busy_admission_uses_capped_exponential_delay_and_stops_on_success() -> None:
    busy = CodedOperationalError(sqlite3.SQLITE_BUSY, "SQLITE_BUSY")
    connection = SequenceConnection([busy, busy, None])
    now = [0.0]
    delays: list[float] = []

    def sleep(delay: float) -> None:
        delays.append(delay)
        now[0] += delay

    attempts = begin_immediate_with_retry(
        connection,
        max_attempts=4,
        deadline_seconds=1.0,
        base_delay_seconds=0.01,
        max_delay_seconds=0.015,
        sleep=sleep,
        monotonic=lambda: now[0],
    )

    assert attempts == 3
    assert connection.calls == 3
    assert delays == [0.01, 0.015]


def test_busy_snapshot_is_not_retried_even_when_primary_code_is_busy() -> None:
    stale = CodedOperationalError(517, "SQLITE_BUSY_SNAPSHOT")
    connection = SequenceConnection([stale, None])

    with pytest.raises(CodedOperationalError) as caught:
        begin_immediate_with_retry(connection)

    assert caught.value is stale
    assert connection.calls == 1


def test_retry_stops_when_deadline_expires() -> None:
    busy = CodedOperationalError(sqlite3.SQLITE_BUSY, "SQLITE_BUSY")
    connection = SequenceConnection([busy, None])
    now = [0.0]

    def sleep(delay: float) -> None:
        now[0] += delay

    with pytest.raises(CodedOperationalError):
        begin_immediate_with_retry(
            connection,
            max_attempts=5,
            deadline_seconds=0.01,
            base_delay_seconds=0.02,
            max_delay_seconds=0.02,
            sleep=sleep,
            monotonic=lambda: now[0],
        )

    assert connection.calls == 1


def test_retry_stops_at_attempt_limit() -> None:
    busy = CodedOperationalError(sqlite3.SQLITE_BUSY, "SQLITE_BUSY")
    connection = SequenceConnection([busy, busy, busy])

    with pytest.raises(CodedOperationalError):
        begin_immediate_with_retry(
            connection, max_attempts=3, deadline_seconds=1, sleep=lambda _: None
        )

    assert connection.calls == 3


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_attempts": 0},
        {"max_attempts": True},
        {"deadline_seconds": -1},
        {"deadline_seconds": float("inf")},
        {"base_delay_seconds": -0.1},
        {"base_delay_seconds": 0.2, "max_delay_seconds": 0.1},
    ],
)
def test_invalid_retry_policy_is_rejected(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        begin_immediate_with_retry(SequenceConnection([None]), **kwargs)


def test_real_sqlite_writer_admission_succeeds_after_owner_releases_slot(tmp_path) -> None:
    database = tmp_path / "writer-admission.sqlite"
    owner = sqlite3.connect(database, timeout=0, check_same_thread=False)
    contender = sqlite3.connect(database, timeout=0)
    owner.execute("PRAGMA journal_mode=WAL")
    owner.execute("CREATE TABLE counter (value INTEGER NOT NULL)")
    owner.execute("INSERT INTO counter VALUES (0)")
    owner.commit()
    owner.execute("BEGIN IMMEDIATE")

    release = threading.Timer(0.03, owner.commit)
    release.start()
    try:
        attempts = begin_immediate_with_retry(
            contender,
            max_attempts=20,
            deadline_seconds=1.0,
            base_delay_seconds=0.005,
            max_delay_seconds=0.02,
        )
        assert attempts > 1
        assert contender.in_transaction
        contender.execute("UPDATE counter SET value = value + 1")
        contender.commit()
        assert owner.execute("SELECT value FROM counter").fetchone()[0] == 1
    finally:
        release.join()
        if contender.in_transaction:
            contender.rollback()
        owner.close()
        contender.close()
