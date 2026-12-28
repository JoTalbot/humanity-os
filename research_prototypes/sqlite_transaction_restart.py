"""Research-only retry of a complete SQLite transaction after BUSY_SNAPSHOT.

The callback is replayed from a fresh transaction and must contain database-only,
repeatable work. Never perform network calls, publish messages, or other external
side effects inside it.
"""
from __future__ import annotations

import math
import sqlite3
import time
from collections.abc import Callable
from typing import Protocol, TypeVar

_Result = TypeVar("_Result")


class _Connection(Protocol):
    @property
    def in_transaction(self) -> bool: ...

    def execute(self, sql: str) -> object: ...

    def commit(self) -> None: ...

    def rollback(self) -> None: ...


def is_retryable_snapshot_error(error: sqlite3.OperationalError) -> bool:
    """Return true only for the exact extended SQLITE_BUSY_SNAPSHOT result."""
    code = getattr(error, "sqlite_errorcode", None)
    name = getattr(error, "sqlite_errorname", None)
    snapshot_code = getattr(sqlite3, "SQLITE_BUSY_SNAPSHOT", 517)
    if code is not None:
        return code == snapshot_code and name in (None, "SQLITE_BUSY_SNAPSHOT")
    return name == "SQLITE_BUSY_SNAPSHOT"


def _validated_seconds(value: float, *, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be finite and non-negative")
    try:
        seconds = float(value)
    except OverflowError as error:
        raise ValueError(f"{name} must be finite and non-negative") from error
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError(f"{name} must be finite and non-negative")
    return seconds


def run_transaction_with_snapshot_retry(
    connection: _Connection,
    operation: Callable[[_Connection], _Result],
    *,
    max_attempts: int = 3,
    deadline_seconds: float = 0.25,
    base_delay_seconds: float = 0.005,
    max_delay_seconds: float = 0.05,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> tuple[_Result, int]:
    """Run and commit a whole transaction, replaying only BUSY_SNAPSHOT.

    The callback is invoked again from a new deferred transaction after a
    stale-snapshot failure. It must not commit/rollback the connection and must
    not perform external side effects. The callback must reread and recompute
    all state on every invocation.

    The deadline bounds time between attempts; it cannot interrupt a SQLite
    call blocked by the connection's own busy timeout.
    """
    deadline = _validated_seconds(deadline_seconds, name="deadline_seconds")
    base_delay = _validated_seconds(base_delay_seconds, name="base_delay_seconds")
    max_delay = _validated_seconds(max_delay_seconds, name="max_delay_seconds")
    if max_delay < base_delay:
        raise ValueError("max_delay_seconds must be >= base_delay_seconds")
    if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
        raise ValueError("max_attempts must be a positive integer")
    if connection.in_transaction:
        raise ValueError("connection must be outside a transaction")

    started = monotonic()
    next_delay = base_delay
    for attempt in range(max_attempts):
        try:
            connection.execute("BEGIN")
            result = operation(connection)
            if not connection.in_transaction:
                raise RuntimeError("operation must not end the transaction")
            connection.commit()
            return result, attempt + 1
        except BaseException as error:
            transaction_was_active = connection.in_transaction
            if transaction_was_active:
                try:
                    connection.rollback()
                except sqlite3.Error as rollback_error:
                    raise rollback_error from error

            retryable = (
                isinstance(error, sqlite3.OperationalError)
                and transaction_was_active
                and is_retryable_snapshot_error(error)
            )
            if not retryable or attempt + 1 >= max_attempts:
                raise

            remaining = deadline - (monotonic() - started)
            if remaining <= 0:
                raise
            delay = min(next_delay, max_delay, remaining)
            if delay > 0:
                sleep(delay)
            if monotonic() - started >= deadline:
                raise
            next_delay = min(next_delay * 2, max_delay)

    raise AssertionError("unreachable")
