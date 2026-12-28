from __future__ import annotations

import sqlite3
from pathlib import Path

from research_prototypes.sqlite_backup_publication import publish_backup


def _database(path: Path, value: str) -> None:
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE item (value TEXT NOT NULL)")
        connection.execute("INSERT INTO item VALUES (?)", (value,))


def test_open_reader_keeps_old_inode_while_new_readers_see_replacement(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.sqlite"
    destination = tmp_path / "backup.sqlite"
    _database(source, "new")
    _database(destination, "old")

    reader = sqlite3.connect(destination)
    try:
        reader.execute("BEGIN")
        assert reader.execute("SELECT value FROM item").fetchone() == ("old",)

        publish_backup(source, destination)

        # The established connection remains attached to the old inode.
        assert reader.execute("SELECT value FROM item").fetchone() == ("old",)
        # A fresh connection resolves the replaced pathname to the new inode.
        with sqlite3.connect(destination) as fresh_reader:
            assert fresh_reader.execute("SELECT value FROM item").fetchone() == (
                "new",
            )
    finally:
        reader.close()
