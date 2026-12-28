"""WAL recovery and reader-pinned checkpoint research probes.

Research-only: these tests cover process termination and SQLite reader
isolation, not OS crashes, power loss, or storage-device durability.
"""
from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

_WAL_COMMIT_WORKER = """
import os
import sqlite3
import sys

database, synchronous = sys.argv[1:]
connection = sqlite3.connect(database, timeout=5)
connection.execute("PRAGMA journal_mode=WAL")
connection.execute(f"PRAGMA synchronous={synchronous}")
connection.execute("PRAGMA wal_autocheckpoint=0")
connection.execute("BEGIN IMMEDIATE")
connection.execute(
    "UPDATE checkpoint SET sequence=10, cursor='new-cursor'"
)
connection.commit()
# Leave committed frames in the WAL; do not run connection-close cleanup.
os._exit(72)
"""


def _initialize_wal(database: Path) -> None:
    with sqlite3.connect(database) as connection:
        mode = connection.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        assert mode.lower() == "wal"
        connection.execute("PRAGMA wal_autocheckpoint=0")
        connection.execute(
            "CREATE TABLE checkpoint "
            "(sequence INTEGER NOT NULL, cursor TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO checkpoint VALUES (0, 'old-cursor')"
        )


def _commit_and_crash(database: Path, synchronous: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", _WAL_COMMIT_WORKER, str(database), synchronous],
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )


@pytest.mark.parametrize("synchronous", ["FULL", "NORMAL"])
def test_committed_wal_frames_recover_after_writer_process_exit(
    tmp_path, synchronous
):
    database = tmp_path / f"crash-{synchronous.lower()}.sqlite"
    _initialize_wal(database)

    result = _commit_and_crash(database, synchronous)

    assert result.returncode == 72, result.stderr
    wal_path = Path(f"{database}-wal")
    assert wal_path.exists()
    assert wal_path.stat().st_size > 0

    with sqlite3.connect(database, timeout=5) as recovered:
        observed = recovered.execute(
            "SELECT sequence, cursor FROM checkpoint"
        ).fetchone()

    assert observed == (10, "new-cursor")


def test_reader_snapshot_pins_wal_checkpoint_until_reader_finishes(tmp_path):
    database = tmp_path / "reader-pinned.sqlite"
    _initialize_wal(database)

    reader = sqlite3.connect(database, timeout=5)
    reader.execute("BEGIN")
    assert reader.execute(
        "SELECT sequence, cursor FROM checkpoint"
    ).fetchone() == (0, "old-cursor")

    try:
        result = _commit_and_crash(database, "FULL")
        assert result.returncode == 72, result.stderr
        assert Path(f"{database}-wal").stat().st_size > 0

        # The established read transaction must retain its original snapshot.
        assert reader.execute(
            "SELECT sequence, cursor FROM checkpoint"
        ).fetchone() == (0, "old-cursor")

        with sqlite3.connect(database, timeout=0.2) as checkpoint:
            checkpoint.execute("PRAGMA busy_timeout=100")
            pinned = checkpoint.execute(
                "PRAGMA wal_checkpoint(TRUNCATE)"
            ).fetchone()
            assert pinned[0] == 1

        reader.commit()
        reader.close()

        with sqlite3.connect(database, timeout=5) as checkpoint:
            checkpoint.execute("PRAGMA busy_timeout=100")
            completed = checkpoint.execute(
                "PRAGMA wal_checkpoint(TRUNCATE)"
            ).fetchone()
            assert completed[0] == 0

        with sqlite3.connect(database, timeout=5) as recovered:
            observed = recovered.execute(
                "SELECT sequence, cursor FROM checkpoint"
            ).fetchone()
        assert observed == (10, "new-cursor")
    finally:
        if reader.in_transaction:
            reader.rollback()
        reader.close()
