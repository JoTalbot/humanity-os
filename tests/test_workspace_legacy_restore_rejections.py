"""Reject unsafe legacy restore inputs before touching the active database."""

import sqlite3

import pytest
from pydantic import ValidationError

from humanity_os.models import KnowledgeRecord
from humanity_os.store import KnowledgeStore


def test_restore_rejects_invalid_backup_without_replacing_active_database(tmp_path):
    database = tmp_path / "active.sqlite3"
    store = KnowledgeStore(database)
    sentinel = KnowledgeRecord(
        kind="observation",
        title="Active database sentinel",
        content="A rejected restore must leave this record untouched.",
    )
    store.create(sentinel)

    invalid_backup = tmp_path / "invalid-backup.sqlite3"
    with sqlite3.connect(invalid_backup) as connection:
        connection.execute(
            """CREATE TABLE knowledge (
                id TEXT PRIMARY KEY,
                visibility TEXT NOT NULL,
                created_at TEXT NOT NULL,
                payload TEXT NOT NULL
            )"""
        )
        connection.execute(
            "INSERT INTO knowledge(id, visibility, created_at, payload) "
            "VALUES ('invalid-record', 'private', '2027-01-01T00:00:00+00:00', '{')"
        )

    safety_backup = tmp_path / "must-not-be-created.sqlite3"
    with pytest.raises(ValidationError):
        store.restore(invalid_backup, safety_backup)

    with sqlite3.connect(database) as connection:
        payloads = [
            KnowledgeRecord.model_validate_json(row[0])
            for row in connection.execute("SELECT payload FROM knowledge")
        ]
    assert [record.id for record in payloads] == [sentinel.id]
    assert [record.content for record in payloads] == [sentinel.content]
    assert not safety_backup.exists()
    assert list(tmp_path.glob(".active.sqlite3.restore-*")) == []


def test_restore_rejects_symlink_backup_without_replacing_active_database(tmp_path):
    database = tmp_path / "active.sqlite3"
    store = KnowledgeStore(database)
    sentinel = KnowledgeRecord(
        kind="observation",
        title="Active database sentinel",
        content="A symlink source must be rejected before backup or replacement.",
    )
    store.create(sentinel)

    valid_backup = tmp_path / "valid-backup.sqlite3"
    store.backup(valid_backup)
    symlink_backup = tmp_path / "backup-link.sqlite3"
    symlink_backup.symlink_to(valid_backup)

    safety_backup = tmp_path / "must-not-be-created.sqlite3"
    with pytest.raises(ValueError, match="regular file"):
        store.restore(symlink_backup, safety_backup)

    with sqlite3.connect(database) as connection:
        restored = KnowledgeRecord.model_validate_json(
            connection.execute("SELECT payload FROM knowledge").fetchone()[0]
        )
    assert restored.id == sentinel.id
    assert restored.content == sentinel.content
    assert not safety_backup.exists()
