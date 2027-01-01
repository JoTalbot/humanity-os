import os
import sqlite3

import pytest

from humanity_os.store import KnowledgeStore


def test_backup_verification_rejects_foreign_key_corruption_before_restore(tmp_path):
    source_path = tmp_path / "corrupt-source.sqlite3"
    backup_path = tmp_path / "corrupt-backup.sqlite3"
    target_path = tmp_path / "clean-target.sqlite3"
    safety_path = tmp_path / "pre-restore.sqlite3"

    KnowledgeStore(source_path)
    with sqlite3.connect(source_path) as source:
        source.execute("PRAGMA foreign_keys = OFF")
        source.execute(
            """INSERT INTO document_chunks(
                id, document_id, ordinal, start_offset, end_offset, content_hash, content
            ) VALUES ('orphan-chunk', 'missing-document', 0, 0, 1, 'hash', 'orphan')"""
        )
        source.commit()

    # SQLite's page-level integrity check does not report FK violations.
    with sqlite3.connect(source_path) as source, sqlite3.connect(backup_path) as backup:
        assert source.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert source.execute("PRAGMA foreign_key_check").fetchone() is not None
        source.backup(backup)

    with pytest.raises(sqlite3.DatabaseError, match="foreign key"):
        KnowledgeStore.verify_backup(backup_path)

    target = KnowledgeStore(target_path)
    with pytest.raises(sqlite3.DatabaseError, match="foreign key"):
        target.restore(backup_path, safety_path)

    assert target.list() == []
    assert not safety_path.exists()
    with sqlite3.connect(target_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_backup_rejects_foreign_key_corruption_and_removes_partial_file(tmp_path):
    source_path = tmp_path / "corrupt-source.sqlite3"
    backup_path = tmp_path / "rejected-backup.sqlite3"

    KnowledgeStore(source_path)
    with sqlite3.connect(source_path) as source:
        source.execute("PRAGMA foreign_keys = OFF")
        source.execute(
            """INSERT INTO document_chunks(
                id, document_id, ordinal, start_offset, end_offset, content_hash, content
            ) VALUES ('orphan-chunk', 'missing-document', 0, 0, 1, 'hash', 'orphan')"""
        )
        source.commit()

    with pytest.raises(sqlite3.DatabaseError, match="foreign key"):
        KnowledgeStore(source_path).backup(backup_path)

    assert not backup_path.exists()


def test_restore_rejects_hard_link_alias_of_active_database(tmp_path):
    target_path = tmp_path / "active.sqlite3"
    source_alias = tmp_path / "backup-alias.sqlite3"
    safety_path = tmp_path / "pre-restore.sqlite3"

    target = KnowledgeStore(target_path)
    os.link(target_path, source_alias)

    with pytest.raises(ValueError, match="Restore source must differ"):
        target.restore(source_alias, safety_path)

    assert not safety_path.exists()
    assert target.list() == []
