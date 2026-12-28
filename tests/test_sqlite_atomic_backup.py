"""Tests for research-only atomic publication of SQLite online backups."""

import sqlite3

import pytest

from research_prototypes.sqlite_atomic_backup import publish_sqlite_backup


def _open_source(path):
    source = sqlite3.connect(path, isolation_level=None)
    source.execute("PRAGMA journal_mode=WAL")
    source.execute("PRAGMA wal_autocheckpoint=0")
    source.execute("CREATE TABLE records (value TEXT NOT NULL)")
    source.execute("INSERT INTO records VALUES ('checkpointed')")
    source.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    source.execute("INSERT INTO records VALUES ('committed-in-wal')")
    return source


def test_publishes_valid_standalone_snapshot_and_replaces_old_backup(tmp_path):
    source = _open_source(tmp_path / "source.db")
    destination = tmp_path / "backup.db"
    destination.write_bytes(b"old-backup")
    try:
        result = publish_sqlite_backup(source, destination)
        assert result == destination
        backup = sqlite3.connect(destination)
        try:
            assert backup.execute(
                "SELECT value FROM records ORDER BY value"
            ).fetchall() == [("checkpointed",), ("committed-in-wal",)]
            assert backup.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert backup.execute("PRAGMA journal_mode").fetchone() == ("delete",)
        finally:
            backup.close()
        assert not list(tmp_path.glob(".backup.db.*.sqlite-backup-tmp"))
    finally:
        source.close()


def test_backup_failure_preserves_existing_destination(tmp_path, monkeypatch):
    import research_prototypes.sqlite_atomic_backup as atomic_backup

    source = _open_source(tmp_path / "source.db")
    destination = tmp_path / "backup.db"
    destination.write_bytes(b"known-good-old-backup")

    def fail_before_validation(_source, _temporary_path):
        raise sqlite3.OperationalError("injected backup interruption")

    monkeypatch.setattr(atomic_backup, "_backup_to_path", fail_before_validation)
    try:
        with pytest.raises(sqlite3.OperationalError, match="injected"):
            publish_sqlite_backup(source, destination)
        assert destination.read_bytes() == b"known-good-old-backup"
        assert not list(tmp_path.glob(".backup.db.*.sqlite-backup-tmp"))
    finally:
        source.close()


def test_invalid_temporary_database_is_not_published(tmp_path, monkeypatch):
    import research_prototypes.sqlite_atomic_backup as atomic_backup

    source = _open_source(tmp_path / "source.db")
    destination = tmp_path / "backup.db"
    destination.write_bytes(b"known-good-old-backup")

    def write_invalid_database(_source, temporary_path):
        temporary_path.write_bytes(b"not a sqlite database")

    monkeypatch.setattr(atomic_backup, "_backup_to_path", write_invalid_database)
    try:
        with pytest.raises(sqlite3.DatabaseError):
            publish_sqlite_backup(source, destination)
        assert destination.read_bytes() == b"known-good-old-backup"
        assert not list(tmp_path.glob(".backup.db.*.sqlite-backup-tmp"))
    finally:
        source.close()


def test_new_destination_is_created_when_no_prior_backup_exists(tmp_path):
    source = _open_source(tmp_path / "source.db")
    destination = tmp_path / "new-backup.db"
    try:
        assert publish_sqlite_backup(source, destination) == destination
        assert destination.is_file()
        backup = sqlite3.connect(destination)
        try:
            assert backup.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        finally:
            backup.close()
    finally:
        source.close()


def test_destination_path_with_uri_reserved_characters(tmp_path):
    source = _open_source(tmp_path / "source.db")
    parent = tmp_path / "backup ?# directory"
    parent.mkdir()
    destination = parent / "backup.db"
    try:
        assert publish_sqlite_backup(source, destination) == destination
        backup = sqlite3.connect(destination)
        try:
            assert backup.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        finally:
            backup.close()
    finally:
        source.close()
