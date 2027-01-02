import os
import sqlite3

import pytest

from humanity_os.models import KnowledgeRecord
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


def test_restore_preserves_knowledge_identity_revisions_and_authorship(tmp_path):
    source_path = tmp_path / "source.sqlite3"
    backup_path = tmp_path / "verified-backup.sqlite3"
    target_path = tmp_path / "target.sqlite3"
    safety_path = tmp_path / "pre-restore.sqlite3"
    from humanity_os.agent_runtime import AgentRuntimeStore
    from humanity_os.auth import AuthStore
    from humanity_os.claim_assessments import ClaimAssessmentStore
    from humanity_os.claim_graph import ClaimGraphStore
    from humanity_os.documents import DocumentStore
    from humanity_os.evidence import EvidenceAssessmentStore
    from humanity_os.memory import MemoryStore
    from humanity_os.reasoning import ReasoningEngine
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID, run_schema_migrations

    workspace_id = OWNER_WORKSPACE_ID
    owner_id = OWNER_PRINCIPAL_ID

    source = KnowledgeStore(source_path)
    DocumentStore(source_path)
    MemoryStore(source_path)
    AgentRuntimeStore(source_path)
    AuthStore(source_path)
    EvidenceAssessmentStore(source_path)
    graph = ClaimGraphStore(source_path)
    ClaimAssessmentStore(source_path)
    ReasoningEngine(source_path, source, graph)
    with sqlite3.connect(source_path) as connection:
        connection.row_factory = sqlite3.Row
        run_schema_migrations(connection)
    original = KnowledgeRecord(
        kind="observation",
        title="Original title",
        content="Original content with provenance.",
    )
    source.create(
        original,
        workspace_id=workspace_id,
        actor_id=owner_id,
    )
    updated = original.model_copy(
        update={
            "title": "Revised title",
            "content": "Revised content with preserved history.",
        }
    )
    source.update(
        updated,
        change_reason="Preserve a meaningful revision during restore",
        actor="owner",
        workspace_id=workspace_id,
        actor_id=owner_id,
        principal_id=owner_id,
    )

    def persisted_rows(database, query):
        with sqlite3.connect(database) as connection:
            return connection.execute(query).fetchall()

    source_knowledge = persisted_rows(
        source_path,
        "SELECT id, visibility, created_at, payload, workspace_id "
        "FROM knowledge ORDER BY id",
    )
    source_revisions = persisted_rows(
        source_path,
        "SELECT record_id, revision, actor, change_reason, created_at, payload, workspace_id "
        "FROM knowledge_revisions ORDER BY record_id, revision",
    )
    source_authorship = persisted_rows(
        source_path,
        "SELECT resource_type, resource_id, workspace_id, actor_kind, actor_id, "
        "visibility FROM resource_authorship "
        "ORDER BY resource_type, resource_id",
    )

    source.backup(backup_path)
    assert KnowledgeStore.verify_backup(backup_path) == 1

    target = KnowledgeStore(target_path)
    target_only = KnowledgeRecord(
        kind="observation",
        title="Target-only record",
        content="This record must be replaced by the verified snapshot.",
    )
    target.create(target_only)

    assert target.restore(backup_path, safety_path) == 1

    assert persisted_rows(
        target_path,
        "SELECT id, visibility, created_at, payload, workspace_id "
        "FROM knowledge ORDER BY id",
    ) == source_knowledge
    assert persisted_rows(
        target_path,
        "SELECT record_id, revision, actor, change_reason, created_at, payload, workspace_id "
        "FROM knowledge_revisions ORDER BY record_id, revision",
    ) == source_revisions
    assert persisted_rows(
        target_path,
        "SELECT resource_type, resource_id, workspace_id, actor_kind, actor_id, "
        "visibility FROM resource_authorship "
        "ORDER BY resource_type, resource_id",
    ) == source_authorship

    restored = target.get(
        original.id,
        workspace_id=workspace_id,
        principal_id=owner_id,
    )
    assert restored.model_dump(exclude={"revision", "updated_at"}) == updated.model_dump(
        exclude={"revision", "updated_at"}
    )
    assert restored.revision == 2
    revisions = target.list_revisions(
        original.id,
        workspace_id=workspace_id,
        principal_id=owner_id,
    )
    assert [revision.revision for revision in revisions] == [2, 1]
    assert revisions[0].snapshot == restored
    assert revisions[1].snapshot.model_dump(
        exclude={"revision", "updated_at"}
    ) == original.model_dump(exclude={"revision", "updated_at"})
    assert revisions[1].snapshot.revision == 1
    assert target.get(target_only.id) is None
    assert [record.id for record in target.list()] == [original.id]

def test_restore_keeps_active_database_when_atomic_replace_fails(tmp_path, monkeypatch):
    source_path = tmp_path / "source.sqlite3"
    backup_path = tmp_path / "verified-backup.sqlite3"
    target_path = tmp_path / "active.sqlite3"
    safety_path = tmp_path / "pre-restore.sqlite3"

    source = KnowledgeStore(source_path)
    source_record = KnowledgeRecord(
        kind="observation",
        title="Backup snapshot",
        content="This record should not replace the active database on failure.",
    )
    source.create(source_record)
    source.backup(backup_path)

    target = KnowledgeStore(target_path)
    active_record = KnowledgeRecord(
        kind="observation",
        title="Active record",
        content="The current database must survive a failed atomic replacement.",
    )
    target.create(active_record)

    def fail_replace(_source, _destination):
        raise OSError("simulated atomic replacement failure")

    monkeypatch.setattr("humanity_os.store.os.replace", fail_replace)

    with pytest.raises(OSError, match="simulated atomic replacement failure"):
        target.restore(backup_path, safety_path)

    assert target.get(active_record.id) == active_record
    assert target.get(source_record.id) is None
    assert KnowledgeStore.verify_backup(safety_path) == 1
    assert list(tmp_path.glob(".active.sqlite3.restore-*.sqlite3")) == []



def test_backup_verification_rejects_non_integer_migration_ledger_before_restore(
    tmp_path,
):
    source_path = tmp_path / "malformed-ledger-source.sqlite3"
    backup_path = tmp_path / "malformed-ledger-backup.sqlite3"
    target_path = tmp_path / "malformed-ledger-target.sqlite3"
    safety_path = tmp_path / "malformed-ledger-safety.sqlite3"

    from humanity_os.app import create_app

    source_app = create_app(str(source_path))
    source = source_app.state.knowledge_store
    source_record = KnowledgeRecord(
        kind="observation",
        title="Source snapshot",
        content="The backup ledger must be validated before it can be restored.",
    )
    source.create(source_record)

    # Rebuild the ledger without SQLite's INTEGER PRIMARY KEY coercion so the
    # backup contains a text-valued version marker despite otherwise valid pages.
    with sqlite3.connect(source_path) as connection:
        version, name, applied_at = connection.execute(
            "SELECT version, name, applied_at FROM schema_migrations ORDER BY version LIMIT 1"
        ).fetchone()
        connection.execute("DROP TABLE schema_migrations")
        connection.execute(
            "CREATE TABLE schema_migrations (version, name TEXT, applied_at TEXT)"
        )
        connection.execute(
            "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
            (str(version), name, applied_at),
        )

    source.backup(backup_path)
    with sqlite3.connect(backup_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert connection.execute(
            "SELECT typeof(version) FROM schema_migrations"
        ).fetchone()[0] == "text"

    with pytest.raises(RuntimeError, match="Non-integer schema migration version"):
        KnowledgeStore.verify_backup(backup_path)

    target = KnowledgeStore(target_path)
    target_record = KnowledgeRecord(
        kind="observation",
        title="Existing target",
        content="The active database must remain untouched.",
    )
    target.create(target_record)

    with pytest.raises(RuntimeError, match="Non-integer schema migration version"):
        target.restore(backup_path, safety_path)

    assert target.get(target_record.id) == target_record
    assert target.get(source_record.id) is None
    assert not safety_path.exists()
    with sqlite3.connect(target_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_backup_restore_rejects_missing_claimed_owner_guard_migration_postcondition(
    tmp_path,
):
    source_path = tmp_path / "missing-owner-guard-source.sqlite3"
    backup_path = tmp_path / "missing-owner-guard-backup.sqlite3"
    target_path = tmp_path / "missing-owner-guard-target.sqlite3"
    safety_path = tmp_path / "missing-owner-guard-safety.sqlite3"

    from humanity_os.app import create_app

    source_app = create_app(str(source_path))
    source = source_app.state.knowledge_store
    source_record = KnowledgeRecord(
        kind="observation",
        title="Untrusted snapshot",
        content="A migration marker cannot substitute for its durable trigger.",
    )
    source.create(source_record)

    # Keep migration 10's durable marker but remove the trigger it promises.
    # SQLite page/FK checks still pass, so only schema postcondition validation
    # can prevent this backup from replacing a healthy active database.
    with sqlite3.connect(source_path) as connection:
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 10"
        ).fetchone() == ("active_human_owner_membership_identity_guard",)
        connection.execute(
            "DROP TRIGGER workspace_memberships_keep_human_owner_identity"
        )

    source.backup(backup_path)
    with sqlite3.connect(backup_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

    with pytest.raises(
        RuntimeError,
        match="Schema migration 10 postcondition failed: missing trigger",
    ):
        KnowledgeStore.verify_backup(backup_path)

    target = KnowledgeStore(target_path)
    target_record = KnowledgeRecord(
        kind="observation",
        title="Trusted active database",
        content="This record must survive rejected restore.",
    )
    target.create(target_record)

    with pytest.raises(
        RuntimeError,
        match="Schema migration 10 postcondition failed: missing trigger",
    ):
        target.restore(backup_path, safety_path)

    assert target.get(target_record.id) == target_record
    assert target.get(source_record.id) is None
    assert not safety_path.exists()
    with sqlite3.connect(target_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
