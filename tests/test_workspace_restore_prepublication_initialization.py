"""Keep the active database intact when staged restore initialization fails."""

import sqlite3

import pytest

from humanity_os.models import KnowledgeRecord
from humanity_os.store import KnowledgeStore


def test_restore_initializes_staged_database_before_replacing_active_database(
    tmp_path, monkeypatch
):
    source_path = tmp_path / "source.sqlite3"
    backup_path = tmp_path / "restore-source.sqlite3"
    target_path = tmp_path / "active.sqlite3"
    safety_path = tmp_path / "pre-restore.sqlite3"

    source = KnowledgeStore(source_path)
    source_record = KnowledgeRecord(
        kind="observation",
        title="Restored source record",
        content="This record must not replace the active database on init failure.",
    )
    source.create(source_record)
    source.backup(backup_path)

    target = KnowledgeStore(target_path)
    active_record = KnowledgeRecord(
        kind="observation",
        title="Active database sentinel",
        content="The active database must survive staged initialization failure.",
    )
    target.create(active_record)

    def fail_staged_initialization(self):
        del self
        raise RuntimeError("simulated staged schema initialization failure")

    monkeypatch.setattr(KnowledgeStore, "_initialise", fail_staged_initialization)

    with pytest.raises(
        RuntimeError, match="simulated staged schema initialization failure"
    ):
        target.restore(backup_path, safety_path)

    # The verified pre-restore snapshot is retained for operator recovery, but
    # the active database is never switched to the uninitialized staged copy.
    assert target.get(active_record.id) == active_record
    assert target.get(source_record.id) is None
    assert KnowledgeStore.verify_backup(safety_path) == 1
    with sqlite3.connect(target_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    assert list(tmp_path.glob(".active.sqlite3.restore-*.sqlite3")) == []
