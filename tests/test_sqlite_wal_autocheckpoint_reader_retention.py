"""Regression coverage for WAL auto-checkpoint behavior with old readers."""
from __future__ import annotations

import itertools
import os
import sqlite3


def _run_batches(database, *, reader_pinned, batches=6):
    writer = sqlite3.connect(database, timeout=0)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("PRAGMA wal_autocheckpoint=10")
    writer.execute("CREATE TABLE payload (value BLOB NOT NULL)")
    writer.commit()

    reader = sqlite3.connect(database, timeout=0) if reader_pinned else None
    if reader is not None:
        reader.execute("BEGIN")
        reader.execute("SELECT count(*) FROM payload").fetchone()

    wal_path = f"{database}-wal"
    sizes = []
    for _ in range(batches):
        writer.executemany(
            "INSERT INTO payload VALUES (?)",
            [(b"x" * 3500,) for _ in range(20)],
        )
        writer.commit()
        sizes.append(os.path.getsize(wal_path) if os.path.exists(wal_path) else 0)

    if reader is not None:
        reader.rollback()
        reader.close()
    writer.close()
    return sizes


def test_pinned_reader_allows_wal_to_grow_past_auto_checkpoint_threshold(tmp_path):
    sizes = _run_batches(tmp_path / "pinned.sqlite", reader_pinned=True)

    assert len(sizes) == 6
    assert sizes[0] > 0
    assert all(later > earlier for earlier, later in itertools.pairwise(sizes))


def test_released_reader_allows_auto_checkpoint_to_reuse_wal_file(tmp_path):
    sizes = _run_batches(tmp_path / "released.sqlite", reader_pinned=False)

    assert len(sizes) == 6
    assert sizes[0] > 0
    assert all(size <= sizes[0] for size in sizes[1:])
