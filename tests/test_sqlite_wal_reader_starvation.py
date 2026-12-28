"""Regression coverage for WAL growth under a pinned read snapshot."""
from __future__ import annotations

import sqlite3

from benchmarks.probe_sqlite_wal_reader_starvation import run_probe


def test_autocheckpoint_does_not_bound_wal_growth_while_reader_is_pinned(tmp_path):
    database = tmp_path / "reader-starvation.sqlite"
    writer = sqlite3.connect(database, timeout=0)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("PRAGMA wal_autocheckpoint=8")
    writer.execute("CREATE TABLE payload (value BLOB NOT NULL)")
    writer.commit()

    reader = sqlite3.connect(database, timeout=0)
    reader.execute("BEGIN")
    reader.execute("SELECT count(*) FROM payload").fetchone()
    wal_path = tmp_path / "reader-starvation.sqlite-wal"
    sizes = []
    checkpoint_progress = []
    try:
        for _ in range(6):
            writer.executemany(
                "INSERT INTO payload VALUES (?)",
                [(b"x" * 4096,) for _ in range(32)],
            )
            writer.commit()
            sizes.append(wal_path.stat().st_size)
            busy, log_frames, checkpointed_frames = writer.execute(
                "PRAGMA wal_checkpoint(PASSIVE)"
            ).fetchone()
            checkpoint_progress.append((busy, log_frames, checkpointed_frames))
        assert sizes == sorted(sizes)
        assert sizes[-1] > sizes[0]
        assert all(busy == 0 for busy, _, _ in checkpoint_progress)
        assert all(
            0 <= checkpointed_frames < log_frames
            for _, log_frames, checkpointed_frames in checkpoint_progress
        )
    finally:
        reader.rollback()
        reader.close()
        writer.close()


def test_autocheckpoint_threshold_is_connection_local(tmp_path):
    database = tmp_path / "connection-local.sqlite"
    writer = sqlite3.connect(database)
    reader = sqlite3.connect(database)
    try:
        writer.execute("PRAGMA wal_autocheckpoint=8")
        assert writer.execute("PRAGMA wal_autocheckpoint").fetchone()[0] == 8
        assert reader.execute("PRAGMA wal_autocheckpoint").fetchone()[0] == 1000
    finally:
        reader.close()
        writer.close()


def test_reader_release_allows_checkpoint_catchup_and_truncation(tmp_path):
    database = tmp_path / "release.sqlite"
    writer = sqlite3.connect(database, timeout=0)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("PRAGMA wal_autocheckpoint=8")
    writer.execute("CREATE TABLE payload (value BLOB NOT NULL)")
    writer.commit()
    reader = sqlite3.connect(database, timeout=0)
    reader.execute("BEGIN")
    reader.execute("SELECT count(*) FROM payload").fetchone()
    writer.executemany(
        "INSERT INTO payload VALUES (?)", [(b"x" * 4096,) for _ in range(64)]
    )
    writer.commit()
    reader.rollback()
    reader.close()
    try:
        busy, log_frames, checkpointed_frames = writer.execute(
            "PRAGMA wal_checkpoint(PASSIVE)"
        ).fetchone()
        assert busy == 0
        assert checkpointed_frames == log_frames
        writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        assert (tmp_path / "release.sqlite-wal").stat().st_size == 0
    finally:
        writer.close()


def test_probe_rejects_degenerate_batch_parameters():
    import pytest

    with pytest.raises(ValueError):
        run_probe(batches=1)
    with pytest.raises(ValueError):
        run_probe(rows_per_batch=0)


def test_probe_reports_incomplete_passive_checkpoints_while_reader_is_pinned():
    result = run_probe()
    progress = result["passive_checkpoint_after_each_batch_while_reader_pinned"]
    assert len(progress) == 6
    assert all(item["busy"] == 0 for item in progress)
    assert all(
        0 <= item["checkpointed_frames"] < item["log_frames"] for item in progress
    )
