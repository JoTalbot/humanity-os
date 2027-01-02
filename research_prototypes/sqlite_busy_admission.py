"""Research-only bounded retry for SQLite BEGIN IMMEDIATE admission.

This helper deliberately retries only the exact SQLITE_BUSY result from writer
admission. It must not be used to retry statements inside an existing
transaction or to recover SQLITE_BUSY_SNAPSHOT.
"""
from __future__ import annotations

import math
import sqlite3
import time
from collections.abc import Callable
from typing import Protocol


class _Connection(Protocol):
    def execute(self, sql: str) -> object: ...


def is_retryable_writer_admission_error(error: sqlite3.OperationalError) -> bool:
    """Return true only for an exact SQLITE_BUSY admission conflict.

    Extended BUSY results (including SQLITE_BUSY_SNAPSHOT), SQLITE_LOCKED,
    and errors without a machine-readable SQLite code/name fail closed.
    """
    code = getattr(error, "sqlite_errorcode", None)
    name = getattr(error, "sqlite_errorname", None)
    if code is not None:
        return code == sqlite3.SQLITE_BUSY and name in (None, "SQLITE_BUSY")
    return name == "SQLITE_BUSY"


def begin_immediate_with_retry(
    connection: _Connection,
    *,
    max_attempts: int = 5,
    deadline_seconds: float = 0.25,
    base_delay_seconds: float = 0.005,
    max_delay_seconds: float = 0.05,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> int:
    """Acquire SQLite's writer slot, returning the number of execute attempts.

    The elapsed-time budget covers time between attempts. A SQLite connection's
    own busy timeout can block inside execute(), so callers must include that
    timeout in their total request budget (or configure timeout=0 when a strict
    outer deadline is required).
    """
    numeric = (deadline_seconds, base_delay_seconds, max_delay_seconds)
    if any(not math.isfinite(value) or value < 0 for value in numeric):
        raise ValueError("retry timing values must be finite and non-negative")
    if max_delay_seconds < base_delay_seconds:
        raise ValueError("max_delay_seconds must be >= base_delay_seconds")
    if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
        raise ValueError("max_attempts must be a positive integer")

    started = monotonic()
    for attempt in range(max_attempts):
        try:
            connection.execute("BEGIN IMMEDIATE")
            return attempt + 1
        except sqlite3.OperationalError as error:
            if not is_retryable_writer_admission_error(error) or attempt + 1 >= max_attempts:
                raise
            remaining = deadline_seconds - (monotonic() - started)
            if remaining <= 0:
                raise
            delay = min(base_delay_seconds * (2**attempt), max_delay_seconds, remaining)
            if delay > 0:
                sleep(delay)
            if monotonic() - started >= deadline_seconds:
                raise
    raise AssertionError("unreachable")
