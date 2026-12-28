from __future__ import annotations

import sqlite3
from pathlib import Path

from research_prototypes.sqlite_backup_publication import publish_backup


def _database(path: Path, value: str) -> None:
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE item (value TEXT NOT NULL)")
        connection.execute("INSERT INTO item VALUES (?)", (value,))


def test_replacing_wal_destination_can_replay_stale_sidecar_into_new_readers(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.sqlite"
    destination = tmp_path / "backup.sqlite"
    _database(source, "new-generation")

    old_destination = sqlite3.connect(destination)
    try:
        assert old_destination.execute("PRAGMA journal_mode=WAL").fetchone() == (
            "wal",
        )
        old_destination.execute(
            "CREATE TABLE item (value TEXT NOT NULL)"
        )
        old_destination.execute("INSERT INTO item VALUES ('old-generation')")
        old_destination.commit()

        wal_path = Path(f"{destination}-wal")
        assert wal_path.exists() and wal_path.stat().st_size > 32

        publish_backup(source, destination)

        # Atomic replacement changes the main database inode, but leaves the
        # old destination's WAL/SHM names beside the newly published database.
        with sqlite3.connect(destination) as fresh_reader:
            assert fresh_reader.execute("SELECT value FROM item").fetchone() == (
                "old-generation",
            )
    finally:
        old_destination.close()

    # Closing the old connection does not necessarily remove the stale WAL.
    # A new connection can continue to report the old generation even though
    # the replaced main database contains the new generation.
    with sqlite3.connect(destination) as reopened:
        assert reopened.execute("SELECT value FROM item").fetchone() == (
            "old-generation",
        )
        assert reopened.execute("PRAGMA integrity_check").fetchone() == ("ok",)
