"""Measure how sqlite3 connection busy timeouts interact with retry deadlines.

Research-only probe. Every scenario uses a disposable WAL database and two
local connections. It never opens the configured HUMANITY OS database.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from research_prototypes.sqlite_busy_admission import begin_immediate_with_retry


def _database(root: Path) -> tuple[sqlite3.Connection, Path]:
    path = root / "busy-deadline.sqlite"
    owner = sqlite3.connect(path, timeout=0, check_same_thread=False)
    owner.execute("PRAGMA journal_mode=WAL")
    owner.execute("CREATE TABLE IF NOT EXISTS marker (value INTEGER NOT NULL)")
    owner.execute("DELETE FROM marker")
    owner.execute("INSERT INTO marker VALUES (0)")
    owner.commit()
    owner.execute("BEGIN IMMEDIATE")
    return owner, path


def _measure_admission(
    root: Path,
    *,
    connect_timeout: float,
    pragma_busy_timeout_ms: int | None,
    lock_hold_seconds: float,
    retry_deadline_seconds: float,
) -> dict[str, Any]:
    owner, path = _database(root)
    contender = sqlite3.connect(path, timeout=connect_timeout)
    if pragma_busy_timeout_ms is not None:
        contender.execute(f"PRAGMA busy_timeout={pragma_busy_timeout_ms}")
    effective_busy_timeout_ms = contender.execute("PRAGMA busy_timeout").fetchone()[0]

    release = threading.Timer(lock_hold_seconds, owner.commit)
    started = time.monotonic()
    release.start()
    try:
        attempts = begin_immediate_with_retry(
            contender,
            max_attempts=50,
            deadline_seconds=retry_deadline_seconds,
            base_delay_seconds=0.002,
            max_delay_seconds=0.01,
        )
        outcome = "acquired"
        error_code = None
        error_name = None
    except sqlite3.OperationalError as error:
        attempts = None
        outcome = "busy_error"
        error_code = getattr(error, "sqlite_errorcode", None)
        error_name = getattr(error, "sqlite_errorname", None)
    finally:
        elapsed = time.monotonic() - started
        release.join()
        if contender.in_transaction:
            contender.rollback()
        contender.close()
        owner.close()

    return {
        "outcome": outcome,
        "attempts": attempts,
        "elapsed_seconds": round(elapsed, 6),
        "retry_deadline_seconds": retry_deadline_seconds,
        "deadline_overshoot_seconds": round(max(0.0, elapsed - retry_deadline_seconds), 6),
        "connect_timeout_seconds": connect_timeout,
        "pragma_busy_timeout_ms": pragma_busy_timeout_ms,
        "effective_busy_timeout_ms": effective_busy_timeout_ms,
        "lock_hold_seconds": lock_hold_seconds,
        "sqlite_errorcode": error_code,
        "sqlite_errorname": error_name,
    }


def _measure_pragma_override(
    root: Path,
    *,
    connect_timeout: float,
    pragma_busy_timeout_ms: int,
    lock_hold_seconds: float,
) -> dict[str, Any]:
    owner, path = _database(root)
    contender = sqlite3.connect(path, timeout=connect_timeout)
    contender.execute(f"PRAGMA busy_timeout={pragma_busy_timeout_ms}")
    effective = contender.execute("PRAGMA busy_timeout").fetchone()[0]
    release = threading.Timer(lock_hold_seconds, owner.commit)
    started = time.monotonic()
    release.start()
    try:
        contender.execute("BEGIN IMMEDIATE")
        outcome = "acquired"
        code = None
        name = None
    except sqlite3.OperationalError as error:
        outcome = "busy_error"
        code = getattr(error, "sqlite_errorcode", None)
        name = getattr(error, "sqlite_errorname", None)
    finally:
        elapsed = time.monotonic() - started
        release.join()
        if contender.in_transaction:
            contender.rollback()
        contender.close()
        owner.close()
    return {
        "outcome": outcome,
        "elapsed_seconds": round(elapsed, 6),
        "connect_timeout_seconds": connect_timeout,
        "pragma_busy_timeout_ms": pragma_busy_timeout_ms,
        "effective_busy_timeout_ms": effective,
        "lock_hold_seconds": lock_hold_seconds,
        "sqlite_errorcode": code,
        "sqlite_errorname": name,
    }


def run_probe() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="humanity-os-busy-deadline-") as directory:
        root = Path(directory)
        return {
            "connection_timeout_can_overshoot_retry_deadline": _measure_admission(
                root,
                connect_timeout=0.20,
                pragma_busy_timeout_ms=None,
                lock_hold_seconds=0.07,
                retry_deadline_seconds=0.02,
            ),
            "zero_busy_timeout_leaves_waiting_to_bounded_retry": _measure_admission(
                root,
                connect_timeout=0,
                pragma_busy_timeout_ms=None,
                lock_hold_seconds=0.12,
                retry_deadline_seconds=0.04,
            ),
            "pragma_zero_overrides_connect_timeout": _measure_pragma_override(
                root,
                connect_timeout=0.20,
                pragma_busy_timeout_ms=0,
                lock_hold_seconds=0.07,
            ),
            "pragma_nonzero_overrides_connect_timeout": _measure_pragma_override(
                root,
                connect_timeout=0,
                pragma_busy_timeout_ms=100,
                lock_hold_seconds=0.04,
            ),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    print(json.dumps(run_probe(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
