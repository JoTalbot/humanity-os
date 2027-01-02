"""Regression coverage for cancellation through sqlite3 backup progress callbacks."""
from __future__ import annotations

import sqlite3

import pytest


class BackupCancelled(RuntimeError):
    pass


def _create_source(path, *, rows=3_000, payload_bytes=1_024):
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute(
        "CREATE TABLE records (id INTEGER PRIMARY KEY, payload BLOB NOT NULL)"
    )
    connection.executemany(
        "INSERT INTO records(payload) VALUES (?)",
        ((b"x" * payload_bytes,) for _ in range(rows)),
    )
    connection.commit()
    return connection


def test_progress_callback_exception_aborts_backup_and_leaves_incomplete_target(
    tmp_path,
):
    source_path = tmp_path / "source.db"
    staging_path = tmp_path / "staging.db"
    source = _create_source(source_path)
    destination = sqlite3.connect(staging_path)
    samples = []

    def cancel(status, remaining, total):
        samples.append((status, remaining, total))
        if remaining > 0:
            raise BackupCancelled("test cancellation")

    try:
        with pytest.raises(BackupCancelled, match="test cancellation"):
            source.backup(destination, pages=1, progress=cancel, sleep=0)
    finally:
        destination.close()
        source.close()

    assert samples
    assert samples[0][1] > 0

    with sqlite3.connect(staging_path) as inspection:
        integrity = inspection.execute("PRAGMA integrity_check").fetchone()[0]
        try:
            copied_rows = inspection.execute(
                "SELECT count(*) FROM records"
            ).fetchone()[0]
        except sqlite3.OperationalError:
            copied_rows = None

    # An integrity-clean partial database is still not a completed backup.
    assert integrity == "ok"
    assert copied_rows != 3_000


def test_terminal_callback_exception_is_raised_after_complete_backup(tmp_path):
    source = _create_source(tmp_path / "source.db", rows=250, payload_bytes=128)
    staging_path = tmp_path / "terminal-callback.db"
    destination = sqlite3.connect(staging_path)
    samples = []

    def fail_on_terminal_notification(status, remaining, total):
        samples.append((status, remaining, total))
        if status == sqlite3.SQLITE_DONE:
            raise BackupCancelled("terminal callback failed")

    try:
        with pytest.raises(BackupCancelled, match="terminal callback failed"):
            source.backup(
                destination,
                pages=1,
                progress=fail_on_terminal_notification,
                sleep=0,
            )
    finally:
        destination.close()
        source.close()

    assert samples
    assert samples[-1][0] == sqlite3.SQLITE_DONE
    assert samples[-1][1] == 0

    # The callback raised after SQLite reported completion; verify the
    # committed destination independently after closing and reopening it.
    with sqlite3.connect(staging_path) as inspection:
        assert inspection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert inspection.execute("SELECT count(*) FROM records").fetchone()[0] == 250


def test_uninterrupted_backup_is_complete_control(tmp_path):
    source = _create_source(tmp_path / "source.db", rows=250, payload_bytes=128)
    destination = sqlite3.connect(tmp_path / "complete.db")
    try:
        source.backup(destination, pages=1)
        assert destination.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert destination.execute("SELECT count(*) FROM records").fetchone()[0] == 250
    finally:
        destination.close()
        source.close()
