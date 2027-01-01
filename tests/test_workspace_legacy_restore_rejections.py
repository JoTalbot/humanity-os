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


def test_restore_rejects_unknown_workspace_reference_before_safety_backup(tmp_path):
    from humanity_os.app import create_app

    source_path = tmp_path / "source.sqlite3"
    backup_path = tmp_path / "orphaned-workspace-backup.sqlite3"
    target_path = tmp_path / "target.sqlite3"
    safety_path = tmp_path / "pre-restore.sqlite3"

    source_app = create_app(str(source_path))
    source_store = source_app.state.knowledge_store
    source_store.create(
        KnowledgeRecord(
            kind="observation",
            title="Workspace reference sentinel",
            content="A backup must not contain an unknown workspace reference.",
        )
    )
    source_store.backup(backup_path)

    # Workspace ownership uses trigger-backed invariants, not SQL foreign keys.
    # Remove the update trigger to model a damaged/legacy backup that bypassed
    # the normal write path while keeping SQLite structurally valid.
    with sqlite3.connect(backup_path) as connection:
        connection.execute(
            "DROP TRIGGER IF EXISTS validate_knowledge_workspace_update"
        )
        connection.execute(
            "DROP TRIGGER IF EXISTS immutable_knowledge_workspace_id"
        )
        connection.execute(
            "UPDATE knowledge SET workspace_id = 'workspace:missing'"
        )

    with pytest.raises(sqlite3.DatabaseError, match="unknown workspace"):
        KnowledgeStore.verify_backup(backup_path)

    target_app = create_app(str(target_path))
    target_store = target_app.state.knowledge_store
    sentinel = KnowledgeRecord(
        kind="observation",
        title="Active target sentinel",
        content="A rejected restore must leave the active database untouched.",
    )
    target_store.create(sentinel)

    with pytest.raises(sqlite3.DatabaseError, match="unknown workspace"):
        target_store.restore(backup_path, safety_path)

    assert target_store.get(sentinel.id) == sentinel
    assert not safety_path.exists()
    assert list(tmp_path.glob(".target.sqlite3.restore-*.sqlite3")) == []
    with sqlite3.connect(target_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []



def test_verify_backup_rejects_non_owner_scope_without_workspace_registry(tmp_path):
    backup_path = tmp_path / "orphaned-legacy-workspace-backup.sqlite3"
    record = KnowledgeRecord(
        kind="observation",
        title="Orphaned legacy workspace",
        content="A legacy backup cannot claim an arbitrary workspace without a registry.",
    )
    with sqlite3.connect(backup_path) as connection:
        connection.execute(
            """CREATE TABLE knowledge (
                id TEXT PRIMARY KEY,
                payload TEXT NOT NULL,
                workspace_id TEXT
            )"""
        )
        connection.execute(
            "INSERT INTO knowledge(id, payload, workspace_id) VALUES (?, ?, ?)",
            (record.id, record.model_dump_json(), "workspace:missing"),
        )

    with pytest.raises(sqlite3.DatabaseError, match="unknown workspace"):
        KnowledgeStore.verify_backup(backup_path)

@pytest.mark.parametrize(
    "table",
    [
        "knowledge",
        "knowledge_revisions",
        "decisions",
        "knowledge_conflicts",
        "evidence_assessments",
        "documents",
        "document_chunks",
        "document_sources",
        "memory_proposals",
        "memory_items",
        "memory_events",
        "agent_runs",
        "agent_events",
        "claims",
        "claim_relations",
        "claim_assessments",
        "reasoning_runs",
        "auth_audit_events",
        "resource_authorship",
    ],
)
@pytest.mark.parametrize("workspace_id", [None, "   "], ids=["null", "blank"])
def test_verify_backup_rejects_null_or_blank_workspace_reference_in_every_scoped_table(
    tmp_path, table, workspace_id
):
    backup_path = tmp_path / f"invalid-{table}-{workspace_id!r}.sqlite3"
    record = KnowledgeRecord(
        kind="observation",
        title="Valid owner-scoped record",
        content="The workspace scope corruption is isolated to the parameterized table.",
    )

    with sqlite3.connect(backup_path) as connection:
        connection.execute("CREATE TABLE workspaces (id TEXT PRIMARY KEY)")
        connection.execute(
            "INSERT INTO workspaces(id) VALUES ('workspace:local-owner')"
        )
        connection.execute(
            """CREATE TABLE knowledge (
                id TEXT PRIMARY KEY,
                visibility TEXT NOT NULL,
                created_at TEXT NOT NULL,
                payload TEXT NOT NULL,
                workspace_id TEXT
            )"""
        )
        connection.execute(
            """INSERT INTO knowledge(id, visibility, created_at, payload, workspace_id)
               VALUES (?, 'private', '2027-01-01T00:00:00+00:00', ?, ?)""",
            (record.id, record.model_dump_json(), "workspace:local-owner"),
        )

        if table != "knowledge":
            # verify_backup checks workspace references before validating the
            # optional table's full schema, so a minimal row isolates this gate.
            connection.execute(
                f'CREATE TABLE "{table}" (workspace_id TEXT)'
            )
            connection.execute(
                f'INSERT INTO "{table}" (workspace_id) VALUES (?)',
                (workspace_id,),
            )
        else:
            connection.execute(
                "UPDATE knowledge SET workspace_id = ?",
                (workspace_id,),
            )

    with pytest.raises(sqlite3.DatabaseError, match="unknown workspace"):
        KnowledgeStore.verify_backup(backup_path)

@pytest.mark.parametrize(
    "table",
    [
        "knowledge",
        "knowledge_revisions",
        "decisions",
        "knowledge_conflicts",
        "evidence_assessments",
        "documents",
        "document_chunks",
        "document_sources",
        "memory_proposals",
        "memory_items",
        "memory_events",
        "agent_runs",
        "agent_events",
        "claims",
        "claim_relations",
        "claim_assessments",
        "reasoning_runs",
        "auth_audit_events",
        "resource_authorship",
    ],
)
def test_verify_backup_rejects_dangling_workspace_reference_in_every_scoped_table(
    tmp_path, table
):
    backup_path = tmp_path / f"dangling-{table}.sqlite3"
    record = KnowledgeRecord(
        kind="observation",
        title="Valid owner-scoped record",
        content="A dangling workspace reference must fail backup verification.",
    )

    with sqlite3.connect(backup_path) as connection:
        connection.execute("CREATE TABLE workspaces (id TEXT PRIMARY KEY)")
        connection.execute(
            "INSERT INTO workspaces(id) VALUES ('workspace:local-owner')"
        )
        connection.execute(
            """CREATE TABLE knowledge (
                id TEXT PRIMARY KEY,
                visibility TEXT NOT NULL,
                created_at TEXT NOT NULL,
                payload TEXT NOT NULL,
                workspace_id TEXT
            )"""
        )
        connection.execute(
            """INSERT INTO knowledge(id, visibility, created_at, payload, workspace_id)
               VALUES (?, 'private', '2027-01-01T00:00:00+00:00', ?, ?)""",
            (record.id, record.model_dump_json(), "workspace:local-owner"),
        )

        if table != "knowledge":
            # Isolate the workspace-reference gate from each optional table's
            # full schema validation, just as the NULL/blank matrix does.
            connection.execute(f'CREATE TABLE "{table}" (workspace_id TEXT)')
            connection.execute(
                f'INSERT INTO "{table}" (workspace_id) VALUES (?)',
                ("workspace:missing",),
            )
        else:
            connection.execute(
                "UPDATE knowledge SET workspace_id = ?",
                ("workspace:missing",),
            )

    with pytest.raises(sqlite3.DatabaseError, match="unknown workspace"):
        KnowledgeStore.verify_backup(backup_path)

@pytest.mark.parametrize("workspace_id", [None, "", "   "], ids=["null", "empty", "whitespace"])
def test_verify_backup_rejects_invalid_workspace_registry_identity(tmp_path, workspace_id):
    backup_path = tmp_path / "invalid-workspace-registry.sqlite3"
    record = KnowledgeRecord(
        kind="observation",
        title="Valid workspace record",
        content="A registry cannot legitimize a blank workspace identity.",
    )

    with sqlite3.connect(backup_path) as connection:
        # SQLite permits NULL in a TEXT PRIMARY KEY on ordinary rowid tables.
        # This models a damaged backup whose bad registry row would otherwise
        # satisfy the LEFT JOIN used by workspace-scoped record validation.
        connection.execute("CREATE TABLE workspaces (id TEXT PRIMARY KEY)")
        connection.execute("INSERT INTO workspaces(id) VALUES (?)", (workspace_id,))
        connection.execute(
            """CREATE TABLE knowledge (
                id TEXT PRIMARY KEY,
                visibility TEXT NOT NULL,
                created_at TEXT NOT NULL,
                payload TEXT NOT NULL,
                workspace_id TEXT
            )"""
        )
        connection.execute(
            """INSERT INTO knowledge(id, visibility, created_at, payload, workspace_id)
               VALUES (?, 'private', '2027-01-01T00:00:00+00:00', ?, ?)""",
            (record.id, record.model_dump_json(), workspace_id),
        )

    with pytest.raises(sqlite3.DatabaseError, match="invalid workspace registry"):
        KnowledgeStore.verify_backup(backup_path)

