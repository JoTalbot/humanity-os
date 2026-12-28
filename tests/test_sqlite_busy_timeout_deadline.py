"""Tests for sqlite3 connection busy-timeout / retry-deadline composition."""
from __future__ import annotations

import sqlite3
import threading
import time

import pytest

from research_prototypes.sqlite_busy_admission import begin_immediate_with_retry


def _locked_database(path):
    owner = sqlite3.connect(path, timeout=0, check_same_thread=False)
    owner.execute("PRAGMA journal_mode=WAL")
    owner.execute("CREATE TABLE marker (value INTEGER NOT NULL)")
    owner.execute("INSERT INTO marker VALUES (0)")
    owner.commit()
    owner.execute("BEGIN IMMEDIATE")
    return owner


def test_connection_busy_timeout_can_exceed_retry_deadline(tmp_path) -> None:
    owner = _locked_database(tmp_path / "overshoot.sqlite")
    contender = sqlite3.connect(tmp_path / "overshoot.sqlite", timeout=0.20)
    release = threading.Timer(0.07, owner.commit)
    started = time.monotonic()
    release.start()
    try:
        attempts = begin_immediate_with_retry(
            contender,
            max_attempts=5,
            deadline_seconds=0.02,
            base_delay_seconds=0.001,
            max_delay_seconds=0.005,
        )
        elapsed = time.monotonic() - started
        assert attempts == 1
        assert elapsed >= 0.045
        assert elapsed > 0.02
        assert contender.in_transaction
    finally:
        release.join()
        if contender.in_transaction:
            contender.rollback()
        contender.close()
        owner.close()


def test_zero_connection_timeout_keeps_retry_wait_inside_deadline(tmp_path) -> None:
    owner = _locked_database(tmp_path / "bounded.sqlite")
    contender = sqlite3.connect(tmp_path / "bounded.sqlite", timeout=0)
    release = threading.Timer(0.15, owner.commit)
    started = time.monotonic()
    release.start()
    try:
        with pytest.raises(sqlite3.OperationalError) as caught:
            begin_immediate_with_retry(
                contender,
                max_attempts=50,
                deadline_seconds=0.04,
                base_delay_seconds=0.002,
                max_delay_seconds=0.005,
            )
        elapsed = time.monotonic() - started
        assert getattr(caught.value, "sqlite_errorcode", None) == sqlite3.SQLITE_BUSY
        assert elapsed < 0.12
        assert not contender.in_transaction
    finally:
        release.join()
        contender.close()
        owner.close()


def test_pragma_busy_timeout_overrides_connect_timeout_in_both_directions(tmp_path) -> None:
    database = tmp_path / "pragma-override.sqlite"
    owner = _locked_database(database)

    immediate = sqlite3.connect(database, timeout=0.20)
    immediate.execute("PRAGMA busy_timeout=0")
    assert immediate.execute("PRAGMA busy_timeout").fetchone()[0] == 0
    started = time.monotonic()
    with pytest.raises(sqlite3.OperationalError):
        immediate.execute("BEGIN IMMEDIATE")
    assert time.monotonic() - started < 0.05
    immediate.close()

    waiting = sqlite3.connect(database, timeout=0)
    waiting.execute("PRAGMA busy_timeout=100")
    assert waiting.execute("PRAGMA busy_timeout").fetchone()[0] == 100
    release = threading.Timer(0.03, owner.commit)
    started = time.monotonic()
    release.start()
    try:
        waiting.execute("BEGIN IMMEDIATE")
        assert time.monotonic() - started >= 0.015
        assert waiting.in_transaction
    finally:
        release.join()
        if waiting.in_transaction:
            waiting.rollback()
        waiting.close()
        owner.close()
