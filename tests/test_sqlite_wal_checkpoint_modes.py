"""Deterministic regression coverage for WAL checkpoint-mode semantics."""
from __future__ import annotations

import sqlite3

import pytest


def _database_with_pinned_reader(path):
    writer = sqlite3.connect(path, timeout=0)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("PRAGMA wal_autocheckpoint=0")
    writer.execute("CREATE TABLE payload (value BLOB NOT NULL)")
    writer.executemany(
        "INSERT INTO payload VALUES (?)", [(b"seed" * 1024,) for _ in range(8)]
    )
    writer.commit()
    reader = sqlite3.connect(path, timeout=0)
    reader.execute("BEGIN")
    reader.execute("SELECT count(*) FROM payload").fetchone()
    writer.executemany(
        "INSERT INTO payload VALUES (?)", [(b"growth" * 1024,) for _ in range(96)]
    )
    writer.commit()
    writer.execute("PRAGMA busy_timeout=0")
    return writer, reader


@pytest.mark.parametrize("mode", ["FULL", "RESTART", "TRUNCATE"])
def test_strong_checkpoint_modes_report_busy_with_old_reader(tmp_path, mode):
    writer, reader = _database_with_pinned_reader(tmp_path / "pinned.sqlite")
    try:
        busy, log_frames, checkpointed_frames = writer.execute(
            f"PRAGMA wal_checkpoint({mode})"
        ).fetchone()
        assert busy == 1
        assert log_frames > 0
        assert checkpointed_frames < log_frames
    finally:
        reader.rollback()
        reader.close()
        writer.close()


def test_passive_can_report_not_busy_while_checkpoint_is_incomplete(tmp_path):
    writer, reader = _database_with_pinned_reader(tmp_path / "passive.sqlite")
    try:
        busy, log_frames, checkpointed_frames = writer.execute(
            "PRAGMA wal_checkpoint(PASSIVE)"
        ).fetchone()
        assert busy == 0
        assert log_frames > 0
        assert checkpointed_frames < log_frames
    finally:
        reader.rollback()
        reader.close()
        writer.close()


@pytest.mark.parametrize("mode", ["PASSIVE", "FULL", "RESTART", "TRUNCATE"])
def test_checkpoint_completes_after_reader_releases_snapshot(tmp_path, mode):
    database = tmp_path / f"released-{mode}.sqlite"
    writer, reader = _database_with_pinned_reader(database)
    try:
        reader.rollback()
        busy, log_frames, checkpointed_frames = writer.execute(
            f"PRAGMA wal_checkpoint({mode})"
        ).fetchone()
        assert busy == 0
        assert log_frames >= 0
        assert checkpointed_frames == log_frames
        if mode == "TRUNCATE":
            assert (tmp_path / f"released-{mode}.sqlite-wal").stat().st_size == 0
    finally:
        reader.close()
        writer.close()
