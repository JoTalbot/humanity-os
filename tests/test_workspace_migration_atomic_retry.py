import json
import sqlite3

import pytest

import humanity_os.schema as schema_module
from humanity_os.app import create_app

_INDEXES = (
    "idx_memory_proposals_workspace_status_created",
    "idx_memory_items_workspace_status_updated",
    "idx_memory_events_workspace_time",
)


def _workspace_query_indexes(connection):
    return {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        )
        if row[0] in _INDEXES
    }


def _domain_table_snapshot(connection):
    """Capture every ordinary table except the migration ledger itself."""
    tables = connection.execute(
        """SELECT name FROM sqlite_master
           WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
             AND name != 'schema_migrations'
           ORDER BY name"""
    ).fetchall()
    snapshot = {}
    for (table_name,) in tables:
        quoted_name = '"' + table_name.replace('"', '""') + '"'
        rows = connection.execute(f"SELECT * FROM {quoted_name}").fetchall()
        snapshot[table_name] = tuple(sorted(rows, key=repr))
    return snapshot


def test_workspace_query_index_migration_rolls_back_and_retries_atomically(
    tmp_path, monkeypatch
):
    database = tmp_path / "workspace-index-migration-retry.sqlite3"
    create_app(str(database))

    # Recreate the exact pending-migration state without changing domain tables.
    with sqlite3.connect(database) as connection:
        connection.execute("DELETE FROM schema_migrations WHERE version = 7")
        for index_name in _INDEXES:
            connection.execute(f'DROP INDEX IF EXISTS "{index_name}"')
        domain_before = _domain_table_snapshot(connection)

    original_migrations = schema_module._MIGRATIONS
    original_migration = next(
        migration
        for version, _, migration in original_migrations
        if version == 7
    )

    def interrupted_migration(connection):
        original_migration(connection)
        raise RuntimeError("injected interruption after index creation")

    monkeypatch.setattr(
        schema_module,
        "_MIGRATIONS",
        tuple(
            (version, name, interrupted_migration if version == 7 else migration)
            for version, name, migration in original_migrations
        ),
    )

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        with pytest.raises(RuntimeError, match="injected interruption"):
            schema_module.run_schema_migrations(connection)

    # The failed migration must roll back both its marker and every partial index.
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT MAX(version) FROM schema_migrations"
        ).fetchone()[0] == 6
        assert _workspace_query_indexes(connection) == set()
        assert _domain_table_snapshot(connection) == domain_before

    # A later startup can safely retry the same migration and reach the full schema.
    monkeypatch.setattr(schema_module, "_MIGRATIONS", original_migrations)
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert schema_module.run_schema_migrations(connection) == 7
        assert schema_module.run_schema_migrations(connection) == 7
        assert _workspace_query_indexes(connection) == set(_INDEXES)
        applied = connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 7"
        ).fetchone()
        assert applied[0] == "workspace_query_indexes"
        connection.row_factory = None
        assert _domain_table_snapshot(connection) == domain_before



def test_populated_workspace_backfill_migration_rolls_back_and_retries(
    tmp_path, monkeypatch
):
    from humanity_os.models import EvidenceLink, KnowledgeRecord, KnowledgeSource
    from humanity_os.store import KnowledgeStore

    database = tmp_path / "populated-workspace-backfill-retry.sqlite3"
    legacy_store = KnowledgeStore(database)
    legacy_record = KnowledgeRecord(
        kind="claim",
        title="Pre-workspace record",
        content="Preserve this legacy content and its revision across retry.",
        visibility="private",
        source_uri="https://example.test/legacy-primary",
        sources=[
            KnowledgeSource(
                id="source:legacy-primary",
                uri="https://example.test/legacy-primary",
                title="Legacy primary source",
                publisher="Example Archive",
                source_type="primary",
                content_hash="a" * 64,
                independence_group_id="archive:legacy",
                canonical_uri="https://example.test/legacy-primary",
            )
        ],
        evidence=[
            EvidenceLink(
                id="evidence:legacy-primary",
                source_id="source:legacy-primary",
                relation="supports",
                excerpt="A preserved provenance excerpt.",
                locator="page 17",
            )
        ],
    )
    legacy_store.create(legacy_record)
    historical_records = [legacy_record]
    second_revision = legacy_store.update(
        legacy_record.model_copy(update={"content": "Second historical snapshot."}),
        change_reason="second migration-preservation revision",
    )
    assert second_revision is not None
    historical_records.append(second_revision)
    legacy_record = legacy_store.update(
        second_revision.model_copy(update={"content": "Third current snapshot."}),
        change_reason="third migration-preservation revision",
    )
    assert legacy_record is not None
    historical_records.append(legacy_record)
    create_app(str(database))

    original_migrations = schema_module._MIGRATIONS
    original_migration = next(
        migration
        for version, _, migration in original_migrations
        if version == 3
    )

    with sqlite3.connect(database) as connection:
        # Recreate migration 3's pending DDL without deleting any domain data.
        connection.execute("DELETE FROM schema_migrations WHERE version = 3")
        artifacts = connection.execute(
            """SELECT type, name FROM sqlite_master
               WHERE (type = 'index' AND name LIKE 'idx_%_workspace_id')
                  OR (type = 'trigger' AND (
                      name LIKE 'validate_%_workspace%'
                      OR name LIKE 'immutable_%_workspace_id'
                      OR name IN ('workspaces_no_delete', 'workspaces_id_immutable')
                  ))"""
        ).fetchall()
        for artifact_type, name in artifacts:
            quoted_name = '"' + name.replace('"', '""') + '"'
            connection.execute(f"DROP {artifact_type.upper()} IF EXISTS {quoted_name}")
        domain_before = _domain_table_snapshot(connection)

    def interrupted_backfill(connection):
        original_migration(connection)
        raise RuntimeError("injected interruption after workspace backfill")

    monkeypatch.setattr(
        schema_module,
        "_MIGRATIONS",
        tuple(
            (version, name, interrupted_backfill if version == 3 else migration)
            for version, name, migration in original_migrations
        ),
    )

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        with pytest.raises(RuntimeError, match="injected interruption"):
            schema_module.run_schema_migrations(connection)

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 3"
        ).fetchone() is None
        assert _domain_table_snapshot(connection) == domain_before
        assert connection.execute(
            "SELECT payload FROM knowledge WHERE id = ?", (legacy_record.id,)
        ).fetchone()[0] == legacy_record.model_dump_json()
        history_during_failure = connection.execute(
            """SELECT record_id, revision, change_reason, payload
               FROM knowledge_revisions WHERE record_id = ? ORDER BY revision""",
            (legacy_record.id,),
        ).fetchall()
        assert [(row[0], row[1], row[2]) for row in history_during_failure] == [
            (legacy_record.id, 1, "record created"),
            (legacy_record.id, 2, "second migration-preservation revision"),
            (legacy_record.id, 3, "third migration-preservation revision"),
        ]
        failed_revision_payloads = [json.loads(row[3]) for row in history_during_failure]
        assert [payload["snapshot"] for payload in failed_revision_payloads] == [
            json.loads(record.model_dump_json()) for record in historical_records
        ]
        assert [
            (payload["record_id"], payload["revision"])
            for payload in failed_revision_payloads
        ] == [(legacy_record.id, 1), (legacy_record.id, 2), (legacy_record.id, 3)]
        assert [payload["change_reason"] for payload in failed_revision_payloads] == [
            "record created",
            "second migration-preservation revision",
            "third migration-preservation revision",
        ]
    monkeypatch.setattr(schema_module, "_MIGRATIONS", original_migrations)
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert schema_module.run_schema_migrations(connection) == 7
        assert schema_module.run_schema_migrations(connection) == 7
        connection.row_factory = None
        assert _domain_table_snapshot(connection) == domain_before
        assert connection.execute(
            "SELECT payload FROM knowledge WHERE id = ?", (legacy_record.id,)
        ).fetchone()[0] == historical_records[-1].model_dump_json()
        retried_history = connection.execute(
            """SELECT payload FROM knowledge_revisions
               WHERE record_id = ? ORDER BY revision""",
            (legacy_record.id,),
        ).fetchall()
        revision_payloads = [json.loads(row[0]) for row in retried_history]
        assert [payload["snapshot"] for payload in revision_payloads] == [
            json.loads(record.model_dump_json()) for record in historical_records
        ]
        assert [
            (payload["record_id"], payload["revision"])
            for payload in revision_payloads
        ] == [(legacy_record.id, 1), (legacy_record.id, 2), (legacy_record.id, 3)]
        assert [payload["change_reason"] for payload in revision_payloads] == [
            "record created",
            "second migration-preservation revision",
            "third migration-preservation revision",
        ]
        assert connection.execute(
            "SELECT workspace_id FROM knowledge WHERE id = ?", (legacy_record.id,)
        ).fetchone()[0] == schema_module.OWNER_WORKSPACE_ID
        assert connection.execute(
            "SELECT workspace_id FROM knowledge_revisions WHERE record_id = ?",
            (legacy_record.id,),
        ).fetchone()[0] == schema_module.OWNER_WORKSPACE_ID
