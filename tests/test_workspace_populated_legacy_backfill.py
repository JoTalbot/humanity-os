"""Exercise the populated pre-workspace schema backfill without data loss."""

import base64
import hashlib
import json
import sqlite3

from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_WORKSPACE_ID, run_schema_migrations

_DOMAIN_TABLES = (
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
)


def _snapshot_without_workspace_id(connection):
    """Capture row values while ignoring the column added by migration 3."""
    snapshot = {}
    for table in _DOMAIN_TABLES:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        ).fetchone()
        if exists is None:
            continue
        columns = [
            row[1]
            for row in connection.execute(f'PRAGMA table_info("{table}")')
            if row[1] != "workspace_id"
        ]
        if not columns:
            continue
        selected = ", ".join(f'"{column}"' for column in columns)
        rows = connection.execute(
            f'SELECT {selected} FROM "{table}"'
        ).fetchall()
        snapshot[table] = tuple(sorted((tuple(row) for row in rows), key=repr))
    return snapshot


def test_populated_pre_workspace_schema_backfills_owner_scope_without_data_loss(
    tmp_path,
):
    from humanity_os.app import create_app

    database = tmp_path / "populated-pre-workspace.sqlite3"
    app = create_app(str(database))

    # Populate several legacy domain families, including immutable revision history.
    knowledge = app.state.knowledge_store
    record = knowledge.create(
        KnowledgeRecord(
            kind="claim",
            title="Legacy record",
            content="Original legacy content must survive the workspace backfill.",
            visibility="private",
        )
    )
    second = knowledge.update(
        record.model_copy(update={"content": "Second legacy revision."}),
        change_reason="legacy revision two",
    )
    assert second is not None
    third = knowledge.update(
        second.model_copy(update={"content": "Current legacy content."}),
        change_reason="legacy revision three",
    )
    assert third is not None

    document = app.state.document_store.create(
        "legacy-source.txt",
        "Legacy document body must remain byte-for-byte stable.",
    )
    original_source_bytes = b"\x00legacy-pdf-source\xff\x10"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO document_sources(
                   document_id, source_sha256, media_type, parser, parser_version,
                   page_count, source_bytes_base64, source_locators_json, workspace_id
               ) VALUES (?, ?, 'application/pdf', 'legacy-fixture', '1', 1, ?, '[]', ?)""",
            (
                document["id"],
                hashlib.sha256(original_source_bytes).hexdigest(),
                base64.b64encode(original_source_bytes).decode("ascii"),
                OWNER_WORKSPACE_ID,
            ),
        )
    proposal = app.state.memory_store.create_proposal(
        title="Legacy proposal",
        content="Legacy proposal content.",
        rationale="Preserve memory history.",
    )
    approved = app.state.memory_store.approve(proposal["id"])
    assert approved is not None

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        # Model a populated pre-workspace database: remove only the tenant-scope
        # DDL and its migration marker, retaining all legacy row identities/data.
        # Migration 7 query indexes require the workspace_id columns introduced by migration 3.
        # Reverting this fixture to a pre-workspace schema must therefore roll back
        # the dependent migration marker as well as migration 3 itself.
        connection.execute("DELETE FROM schema_migrations WHERE version IN (3, 7)")
        for name, table_name, sql in connection.execute(
            "SELECT name, tbl_name, sql FROM sqlite_master WHERE type = 'index'"
        ).fetchall():
            if table_name in _DOMAIN_TABLES and sql and "workspace_id" in sql.lower():
                quoted = '"' + name.replace('"', '""') + '"'
                connection.execute(f"DROP INDEX IF EXISTS {quoted}")

        for name, table_name, sql in connection.execute(
            "SELECT name, tbl_name, sql FROM sqlite_master WHERE type = 'trigger'"
        ).fetchall():
            if table_name in _DOMAIN_TABLES and sql and "workspace_id" in sql.lower():
                quoted = '"' + name.replace('"', '""') + '"'
                connection.execute(f"DROP TRIGGER IF EXISTS {quoted}")
        # These two triggers are also owned by migration 3 but are attached to
        # the workspaces table rather than one of the legacy domain tables.
        connection.execute("DROP TRIGGER IF EXISTS workspaces_no_delete")
        connection.execute("DROP TRIGGER IF EXISTS workspaces_id_immutable")

        for table in _DOMAIN_TABLES:
            columns = {
                row["name"]
                for row in connection.execute(f'PRAGMA table_info("{table}")')
            }
            if "workspace_id" in columns:
                connection.execute(
                    f'ALTER TABLE "{table}" DROP COLUMN workspace_id'
                )

        legacy_snapshot = _snapshot_without_workspace_id(connection)
        legacy_ledger = [
            tuple(row)
            for row in connection.execute(
                "SELECT version, name, applied_at FROM schema_migrations ORDER BY version"
            )
        ]
        legacy_revision_rows = connection.execute(
            """SELECT record_id, revision, change_reason, payload
               FROM knowledge_revisions WHERE record_id = ? ORDER BY revision""",
            (record.id,),
        ).fetchall()
        assert [row["revision"] for row in legacy_revision_rows] == [1, 2, 3]
        # Persist the reconstructed legacy state before the migration runner opens
        # its own BEGIN IMMEDIATE transaction.
        connection.commit()

        # Interrupt migration 3 after its additive DDL has begun. SQLite must
        # roll back every column, index, and trigger created by this migration.
        denied_trigger = "immutable_auth_audit_events_workspace_id"
        denied_trigger_attempted = False

        def interrupt_migration(action, argument1, argument2, database_name, trigger_name):
            nonlocal denied_trigger_attempted
            del argument2, database_name, trigger_name
            if action == sqlite3.SQLITE_CREATE_TRIGGER and argument1 == denied_trigger:
                denied_trigger_attempted = True
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        connection.set_authorizer(interrupt_migration)
        try:
            try:
                run_schema_migrations(connection)
            except sqlite3.DatabaseError as error:
                assert error.sqlite_errorcode == sqlite3.SQLITE_AUTH, (
                    "migration failed for a reason other than the denied trigger creation"
                )
            else:
                raise AssertionError("migration 3 interruption was not propagated")
        finally:
            connection.set_authorizer(None)

        assert denied_trigger_attempted, (
            "migration did not reach the intended trigger-creation fault boundary"
        )
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 3"
        ).fetchone() is None
        for table in _DOMAIN_TABLES:
            columns = {
                row["name"]
                for row in connection.execute(f'PRAGMA table_info("{table}")')
            }
            assert "workspace_id" not in columns
        workspace_indexes = connection.execute(
            """SELECT name FROM sqlite_master
               WHERE type = 'index'
                 AND (name LIKE 'idx_%_workspace_id'
                      OR name = 'idx_document_chunks_workspace_document')"""
        ).fetchall()
        assert workspace_indexes == []
        workspace_triggers = connection.execute(
            """SELECT name FROM sqlite_master
               WHERE type = 'trigger'
                 AND (name LIKE 'validate_%_workspace_%'
                      OR name LIKE 'validate_%_workspace'
                      OR name LIKE 'immutable_%_workspace_id'
                      OR name IN ('workspaces_no_delete', 'workspaces_id_immutable')
                      OR name LIKE 'validate_memory_items_source_chunk_%_workspace')"""
        ).fetchall()
        assert workspace_triggers == []
        assert _snapshot_without_workspace_id(connection) == legacy_snapshot
        assert [
            tuple(row)
            for row in connection.execute(
                "SELECT version, name, applied_at FROM schema_migrations ORDER BY version"
            )
        ] == legacy_ledger

        # Retry from the untouched legacy schema; it must complete idempotently.
        assert run_schema_migrations(connection) == 8

        # Every legacy row is assigned to the local owner's private workspace.
        for table in _DOMAIN_TABLES:
            columns = {
                row["name"]
                for row in connection.execute(f'PRAGMA table_info("{table}")')
            }
            if "workspace_id" not in columns:
                continue
            assert connection.execute(
                f'SELECT COUNT(*) FROM "{table}" WHERE workspace_id != ?',
                (OWNER_WORKSPACE_ID,),
            ).fetchone()[0] == 0

        assert _snapshot_without_workspace_id(connection) == legacy_snapshot
        migrated_revisions = connection.execute(
            """SELECT record_id, revision, change_reason, payload
               FROM knowledge_revisions WHERE record_id = ? ORDER BY revision""",
            (record.id,),
        ).fetchall()
        assert [tuple(row) for row in migrated_revisions] == [
            tuple(row) for row in legacy_revision_rows
        ]
        assert connection.execute(
            "SELECT id FROM documents WHERE id = ?", (document["id"],)
        ).fetchone()[0] == document["id"]
        source = connection.execute(
            """SELECT source_sha256, source_bytes_base64, workspace_id
               FROM document_sources WHERE document_id = ?""",
            (document["id"],),
        ).fetchone()
        assert source["source_sha256"] == hashlib.sha256(
            original_source_bytes
        ).hexdigest()
        assert base64.b64decode(source["source_bytes_base64"]) == original_source_bytes
        assert source["workspace_id"] == OWNER_WORKSPACE_ID
        assert connection.execute(
            "SELECT id FROM memory_proposals WHERE id = ?", (proposal["id"],)
        ).fetchone()[0] == proposal["id"]
        assert connection.execute(
            "SELECT id FROM memory_items WHERE id = ?", (approved["id"],)
        ).fetchone()[0] == approved["id"]
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

        # Reapplying the complete migration runner must be idempotent.
        assert run_schema_migrations(connection) == 8
        assert _snapshot_without_workspace_id(connection) == legacy_snapshot


def test_workspace_backfill_defers_without_partial_ddl_when_domain_catalog_is_incomplete(
    tmp_path,
):
    import humanity_os.schema as schema_module

    database = tmp_path / "incomplete-domain-catalog.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        # Model startup before the final domain store has initialized its table.
        # Migration 3 must preflight the complete catalog before altering any table.
        for table in _DOMAIN_TABLES[:-1]:
            connection.execute(
                f'CREATE TABLE "{table}" (id TEXT PRIMARY KEY, payload TEXT)'
            )
        connection.execute(
            "INSERT INTO knowledge(id, payload) VALUES ('legacy-row', 'unchanged')"
        )

        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (_DOMAIN_TABLES[-1],),
        ).fetchone() is None
        assert (
            schema_module._migration_003_domain_workspace_ownership(connection) is False
        )

        # Deferral must be side-effect free: no earlier table receives a tenant
        # column, index, or trigger while the final required table is absent.
        for table in _DOMAIN_TABLES[:-1]:
            columns = {
                row["name"]
                for row in connection.execute(f'PRAGMA table_info("{table}")')
            }
            assert "workspace_id" not in columns, table
        workspace_objects = connection.execute(
            """SELECT type, name FROM sqlite_master
               WHERE (type = 'index' AND name LIKE 'idx_%_workspace_id')
                  OR (type = 'trigger' AND name LIKE '%_workspace%')
               ORDER BY type, name"""
        ).fetchall()
        assert workspace_objects == []
        assert [
            tuple(row)
            for row in connection.execute("SELECT id, payload FROM knowledge")
        ] == [("legacy-row", "unchanged")]


def test_verified_pre_workspace_backup_restores_then_retries_backfill(tmp_path):
    """A verified legacy snapshot remains recoverable across workspace backfill."""
    from humanity_os.app import create_app
    from humanity_os.store import KnowledgeStore

    database = tmp_path / "legacy-source.sqlite3"
    app = create_app(str(database))
    knowledge = app.state.knowledge_store
    record = knowledge.create(
        KnowledgeRecord(
            kind="observation",
            title="Legacy backup record",
            content="The verified pre-migration snapshot must retain this content.",
        )
    )
    updated = knowledge.update(
        record.model_copy(update={"content": "Legacy revision after update."}),
        change_reason="Preserve pre-migration revision history",
    )
    assert updated is not None

    document = app.state.document_store.create(
        "legacy-backup-source.txt",
        "The original document source must survive backup, restore and migration.",
    )
    source_bytes = b"\x00legacy-backup-source\xff\x10"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO document_sources(
                   document_id, source_sha256, media_type, parser, parser_version,
                   page_count, source_bytes_base64, source_locators_json, workspace_id
               ) VALUES (?, ?, 'application/pdf', 'legacy-fixture', '1', 1, ?, '[]', ?)""",
            (
                document["id"],
                hashlib.sha256(source_bytes).hexdigest(),
                base64.b64encode(source_bytes).decode("ascii"),
                OWNER_WORKSPACE_ID,
            ),
        )
    proposal = app.state.memory_store.create_proposal(
        title="Legacy backup memory",
        content="Preserve the pending and approved memory lifecycle.",
        rationale="Restore must preserve append-only memory history.",
    )
    approved = app.state.memory_store.approve(proposal["id"])
    assert approved is not None

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        # Migration 7 query indexes depend on migration 3 workspace columns.
        # A reconstructed pre-workspace backup must not retain migration 7's marker
        # after its dependent indexes are removed.
        connection.execute("DELETE FROM schema_migrations WHERE version IN (3, 7)")
        for name, table_name, sql in connection.execute(
            "SELECT name, tbl_name, sql FROM sqlite_master WHERE type = 'index'"
        ).fetchall():
            if table_name in _DOMAIN_TABLES and sql and "workspace_id" in sql.lower():
                quoted = '"' + name.replace('"', '""') + '"'
                connection.execute(f"DROP INDEX IF EXISTS {quoted}")
        for name, table_name, sql in connection.execute(
            "SELECT name, tbl_name, sql FROM sqlite_master WHERE type = 'trigger'"
        ).fetchall():
            if table_name in _DOMAIN_TABLES and sql and "workspace_id" in sql.lower():
                quoted = '"' + name.replace('"', '""') + '"'
                connection.execute(f"DROP TRIGGER IF EXISTS {quoted}")
        connection.execute("DROP TRIGGER IF EXISTS workspaces_no_delete")
        connection.execute("DROP TRIGGER IF EXISTS workspaces_id_immutable")
        for table in _DOMAIN_TABLES:
            columns = {
                row["name"]
                for row in connection.execute(f'PRAGMA table_info("{table}")')
            }
            if "workspace_id" in columns:
                connection.execute(f'ALTER TABLE "{table}" DROP COLUMN workspace_id')

        legacy_snapshot = _snapshot_without_workspace_id(connection)
        legacy_ledger = [
            tuple(row)
            for row in connection.execute(
                "SELECT version, name, applied_at FROM schema_migrations ORDER BY version"
            )
        ]
        connection.commit()

    # The pre-migration backup is verified while the database still has its
    # historical schema and its deliberately deferred migration-3 marker.
    backup_path = tmp_path / "verified-pre-migration.sqlite3"
    KnowledgeStore(database).backup(backup_path)
    assert KnowledgeStore.verify_backup(backup_path) == 1
    with sqlite3.connect(backup_path) as connection:
        assert _snapshot_without_workspace_id(connection) == legacy_snapshot
        assert [
            tuple(row)
            for row in connection.execute(
                "SELECT version, name, applied_at FROM schema_migrations ORDER BY version"
            )
        ] == legacy_ledger

    # Restore into a separate target containing data that must be preserved in
    # the pre-restore safety snapshot, then migrate the restored legacy database.
    target_path = tmp_path / "restore-target.sqlite3"
    target = KnowledgeStore(target_path)
    target_record = KnowledgeRecord(
        kind="observation",
        title="Restore target sentinel",
        content="The safety backup must retain the replaced target.",
    )
    target.create(target_record)
    safety_path = tmp_path / "pre-restore-safety.sqlite3"
    assert target.restore(backup_path, safety_path) == 1
    assert KnowledgeStore.verify_backup(safety_path) == 1
    with sqlite3.connect(safety_path) as connection:
        safety_payloads = [
            json.loads(row[0])
            for row in connection.execute("SELECT payload FROM knowledge")
        ]
        assert [payload["title"] for payload in safety_payloads] == [
            "Restore target sentinel"
        ]

    with sqlite3.connect(target_path) as connection:
        assert _snapshot_without_workspace_id(connection) == legacy_snapshot
        restored_ledger = {
            version: (name, applied_at)
            for version, name, applied_at in connection.execute(
                "SELECT version, name, applied_at FROM schema_migrations ORDER BY version"
            )
        }
        # Restore now completes deferred migrations before replacing the active DB.
        # Existing migration records retain their timestamps; the previously
        # deferred workspace backfill and its dependent query indexes are recorded.
        for version, name, applied_at in legacy_ledger:
            assert restored_ledger[version] == (name, applied_at)
        assert restored_ledger[3][0] == "domain_workspace_ownership"
        assert restored_ledger[7][0] == "workspace_query_indexes"
        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'index' "
            "AND name = 'idx_memory_proposals_workspace_status_created'"
        ).fetchone() is not None
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

    # Normal application startup initializes the stores and retries the deferred
    # migration. It must preserve every legacy row and assign owner scope only.
    create_app(str(target_path))
    with sqlite3.connect(target_path) as connection:
        connection.row_factory = sqlite3.Row
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 3"
        ).fetchone() is not None
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 7"
        ).fetchone() is not None
        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'index' "
            "AND name = 'idx_memory_proposals_workspace_status_created'"
        ).fetchone() is not None
        assert _snapshot_without_workspace_id(connection) == legacy_snapshot
        for table in _DOMAIN_TABLES:
            columns = {
                row["name"]
                for row in connection.execute(f'PRAGMA table_info("{table}")')
            }
            assert "workspace_id" in columns, table
            assert connection.execute(
                f'SELECT COUNT(*) FROM "{table}" WHERE workspace_id != ?',
                (OWNER_WORKSPACE_ID,),
            ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT id FROM knowledge WHERE id = ?", (target_record.id,)
        ).fetchone() is None
        assert connection.execute(
            "SELECT id FROM documents WHERE id = ?", (document["id"],)
        ).fetchone()[0] == document["id"]
        restored_source = connection.execute(
            """SELECT source_sha256, source_bytes_base64
               FROM document_sources WHERE document_id = ?""",
            (document["id"],),
        ).fetchone()
        assert restored_source["source_sha256"] == hashlib.sha256(
            source_bytes
        ).hexdigest()
        assert base64.b64decode(restored_source["source_bytes_base64"]) == source_bytes
        assert connection.execute(
            "SELECT id FROM memory_proposals WHERE id = ?", (proposal["id"],)
        ).fetchone()[0] == proposal["id"]
        assert connection.execute(
            "SELECT id FROM memory_items WHERE id = ?", (approved["id"],)
        ).fetchone()[0] == approved["id"]
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

    # Migration of the restored target must not mutate the independently kept
    # pre-migration backup or its historical migration ledger.
    assert KnowledgeStore.verify_backup(backup_path) == 1
    with sqlite3.connect(backup_path) as connection:
        assert _snapshot_without_workspace_id(connection) == legacy_snapshot
        assert [
            tuple(row)
            for row in connection.execute(
                "SELECT version, name, applied_at FROM schema_migrations ORDER BY version"
            )
        ] == legacy_ledger
