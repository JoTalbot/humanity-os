"""WAL backup must capture committed data absent from the main database file."""

import os
import shutil
import sqlite3

import pytest


@pytest.mark.skipif(os.name != "posix", reason="open-database file-copy semantics vary by platform")
def test_online_backup_includes_wal_commits_omitted_by_main_file_copy(tmp_path):
    source_path = tmp_path / "source.db"
    raw_copy_path = tmp_path / "raw-main-only.db"
    backup_path = tmp_path / "online-backup.db"
    source = sqlite3.connect(source_path, isolation_level=None)
    source.execute("PRAGMA journal_mode=WAL")
    source.execute("PRAGMA wal_autocheckpoint=0")
    source.execute("CREATE TABLE records (value TEXT NOT NULL)")
    source.execute("INSERT INTO records VALUES ('checkpointed')")
    source.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    source.execute("INSERT INTO records VALUES ('committed-in-wal')")

    # Keep the source connection open: the latest commit remains in the WAL.
    assert (tmp_path / "source.db-wal").exists()
    shutil.copyfile(source_path, raw_copy_path)
    raw_copy = sqlite3.connect(raw_copy_path)
    destination = sqlite3.connect(backup_path)
    try:
        source.backup(destination)
        source_values = source.execute("SELECT value FROM records ORDER BY value").fetchall()
        raw_values = raw_copy.execute("SELECT value FROM records ORDER BY value").fetchall()
        backup_values = destination.execute("SELECT value FROM records ORDER BY value").fetchall()
        assert source_values == [("checkpointed",), ("committed-in-wal",)]
        assert raw_values == [("checkpointed",)]
        assert backup_values == source_values
        assert destination.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        destination.close()
        raw_copy.close()
        source.close()
