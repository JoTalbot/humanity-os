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
        snapshot[table_name] = tuple(sorted((tuple(row) for row in rows), key=repr))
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
            "SELECT 1 FROM schema_migrations WHERE version = 7"
        ).fetchone() is None
        assert _workspace_query_indexes(connection) == set()
        assert _domain_table_snapshot(connection) == domain_before

    # A later startup can safely retry the same migration and reach the full schema.
    monkeypatch.setattr(schema_module, "_MIGRATIONS", original_migrations)
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert schema_module.run_schema_migrations(connection) == 12
        assert schema_module.run_schema_migrations(connection) == 12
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
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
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
        assert schema_module.run_schema_migrations(connection) == 12
        assert schema_module.run_schema_migrations(connection) == 12
        connection.row_factory = None
        assert _domain_table_snapshot(connection) == domain_before
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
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



def test_fresh_workspace_migration_bootstraps_owner_and_is_idempotent(tmp_path):
    database = tmp_path / "fresh-workspace-bootstrap.sqlite3"

    # First startup applies every migration to a genuinely empty SQLite file.
    create_app(str(database))
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        latest_version = schema_module._MIGRATIONS[-1][0]
        assert schema_module.run_schema_migrations(connection) == latest_version

        owner = connection.execute(
            """SELECT p.status, w.kind, w.privacy_mode, m.role, m.status
               FROM principals AS p
               JOIN workspaces AS w ON w.created_by_principal_id = p.id
               JOIN workspace_memberships AS m
                 ON m.workspace_id = w.id AND m.principal_id = p.id
               WHERE p.id = ? AND w.id = ?""",
            (schema_module.OWNER_PRINCIPAL_ID, schema_module.OWNER_WORKSPACE_ID),
        ).fetchone()
        assert tuple(owner) == ("active", "personal", "private", "owner", "active")

        applied = connection.execute(
            "SELECT version, name FROM schema_migrations ORDER BY version"
        ).fetchall()
        assert [row["version"] for row in applied] == list(
            range(1, latest_version + 1)
        )
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        domain_before = _domain_table_snapshot(connection)

        # A second startup must neither recreate identity rows nor mutate domain data.
        assert schema_module.run_schema_migrations(connection) == latest_version
        assert _domain_table_snapshot(connection) == domain_before
        assert connection.execute(
            "SELECT COUNT(*) FROM principals WHERE id = ?",
            (schema_module.OWNER_PRINCIPAL_ID,),
        ).fetchone()[0] == 1
        assert connection.execute(
            "SELECT COUNT(*) FROM workspaces WHERE id = ?",
            (schema_module.OWNER_WORKSPACE_ID,),
        ).fetchone()[0] == 1
        assert connection.execute(
            "SELECT COUNT(*) FROM workspace_memberships WHERE workspace_id = ?",
            (schema_module.OWNER_WORKSPACE_ID,),
        ).fetchone()[0] == 1
        assert connection.execute(
            """SELECT COUNT(*) FROM workspaces
               WHERE created_by_principal_id = ? AND kind = 'personal'""",
            (schema_module.OWNER_PRINCIPAL_ID,),
        ).fetchone()[0] == 1
        assert connection.execute(
            """SELECT COUNT(*) FROM workspace_memberships
               WHERE principal_id = ? AND role = 'owner' AND status = 'active'""",
            (schema_module.OWNER_PRINCIPAL_ID,),
        ).fetchone()[0] == 1



def test_owner_bootstrap_migration_rolls_back_identity_rows_and_retries(
    tmp_path, monkeypatch
):
    database = tmp_path / "owner-bootstrap-interruption.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TABLE owner_identity (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                password_hash TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO owner_identity(id, password_hash, updated_at)
               VALUES (1, 'legacy-owner-hash', '2026-01-01T00:00:00+00:00')"""
        )
        connection.execute(
            """CREATE TABLE auth_sessions (
                token_hash TEXT PRIMARY KEY,
                csrf_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO auth_sessions(
                   token_hash, csrf_hash, created_at, expires_at
               ) VALUES (
                   'legacy-session', 'legacy-csrf',
                   '2026-01-01T00:00:00+00:00', '2099-01-01T00:00:00+00:00'
               )"""
        )

    original_migrations = schema_module._MIGRATIONS
    original_migration = next(
        migration
        for version, _, migration in original_migrations
        if version == 1
    )

    def interrupted_bootstrap(connection):
        original_migration(connection)
        raise RuntimeError("injected interruption after owner bootstrap")

    monkeypatch.setattr(
        schema_module,
        "_MIGRATIONS",
        tuple(
            (version, name, interrupted_bootstrap if version == 1 else migration)
            for version, name, migration in original_migrations
        ),
    )

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        with pytest.raises(RuntimeError, match="injected interruption"):
            schema_module.run_schema_migrations(connection)

    # Identity rows, membership guards, and the migration marker are one unit:
    # a failed bootstrap must leave the pre-migration database usable.
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM schema_migrations"
        ).fetchone()[0] == 0
        for table in (
            "principals",
            "workspaces",
            "workspace_memberships",
            "service_identities",
        ):
            assert connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                (table,),
            ).fetchone() is None
        assert connection.execute(
            """SELECT token_hash, csrf_hash FROM auth_sessions"""
        ).fetchall() == [("legacy-session", "legacy-csrf")]
        assert connection.execute(
            "SELECT password_hash FROM owner_identity WHERE id = 1"
        ).fetchone()[0] == "legacy-owner-hash"

    monkeypatch.setattr(schema_module, "_MIGRATIONS", original_migrations)
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        # Migration 3 correctly waits for all domain stores to be initialized;
        # migrations 1 and 2 can still be retried without losing owner credentials.
        assert schema_module.run_schema_migrations(connection) == 2
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 1"
        ).fetchone()[0] == "identity_and_workspace_primitives"
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 2"
        ).fetchone()[0] == "principal_scoped_credentials"
        assert tuple(connection.execute(
            "SELECT id, kind, status FROM principals WHERE id = ?",
            (schema_module.OWNER_PRINCIPAL_ID,),
        ).fetchone()) == (
            schema_module.OWNER_PRINCIPAL_ID,
            "human",
            "active",
        )
        assert tuple(connection.execute(
            "SELECT id, kind, privacy_mode FROM workspaces WHERE id = ?",
            (schema_module.OWNER_WORKSPACE_ID,),
        ).fetchone()) == (
            schema_module.OWNER_WORKSPACE_ID,
            "personal",
            "private",
        )
        assert tuple(connection.execute(
            """SELECT role, status FROM workspace_memberships
               WHERE workspace_id = ? AND principal_id = ?""",
            (schema_module.OWNER_WORKSPACE_ID, schema_module.OWNER_PRINCIPAL_ID),
        ).fetchone()) == ("owner", "active")
        assert connection.execute(
            """SELECT credential_hash FROM principal_credentials
               WHERE principal_id = ? AND credential_type = 'password'""",
            (schema_module.OWNER_PRINCIPAL_ID,),
        ).fetchone()[0] == "legacy-owner-hash"
        assert connection.execute(
            "SELECT COUNT(*) FROM auth_sessions"
        ).fetchone()[0] == 0



def test_fresh_workspace_migration_installs_scope_guards_on_every_domain_table(tmp_path):
    database = tmp_path / "fresh-workspace-scope-contract.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        expected_tables = set(schema_module._RESOURCE_AUTHORSHIP_TABLES)
        migrated_tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert expected_tables <= migrated_tables

        for table in sorted(expected_tables):
            columns = {
                row["name"]: row
                for row in connection.execute(f'PRAGMA table_info("{table}")')
            }
            workspace_column = columns["workspace_id"]
            assert workspace_column["notnull"] == 1, table
            assert workspace_column["dflt_value"] == "'workspace:local-owner'", table

            for suffix in ("insert", "update"):
                trigger_name = f"validate_{table}_workspace_{suffix}"
                assert connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'trigger' AND name = ?",
                    (trigger_name,),
                ).fetchone() is not None, trigger_name

            immutable_trigger = f"immutable_{table}_workspace_id"
            assert connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'trigger' AND name = ?",
                (immutable_trigger,),
            ).fetchone() is not None, immutable_trigger

        # The database boundary must reject an unknown tenant even when callers
        # bypass HTTP authorization middleware.
        with pytest.raises(sqlite3.IntegrityError, match="unknown workspace_id"):
            connection.execute(
                """INSERT INTO reasoning_runs(id, created_at, payload, workspace_id)
                   VALUES (
                       'scope-guard-probe', '2026-12-31T00:00:00+00:00',
                       '{}', 'workspace:does-not-exist'
                   )"""
            )
        assert connection.execute(
            "SELECT COUNT(*) FROM reasoning_runs WHERE id = 'scope-guard-probe'"
        ).fetchone()[0] == 0



def test_populated_01_database_migration_rolls_back_and_retries_without_data_loss(
    tmp_path, monkeypatch
):
    """Exercise migration from the pre-workspace 0.1 SQLite table shapes."""
    from datetime import UTC, datetime

    from humanity_os.models import KnowledgeRecord, KnowledgeRevision

    database = tmp_path / "populated-01-legacy.sqlite3"
    created_at = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)
    record = KnowledgeRecord(
        id="legacy-01-record",
        kind="claim",
        title="0.1 record",
        content="Preserve the original 0.1 payload byte-for-byte.",
        visibility="private",
        source_uri="https://example.test/legacy-01",
        revision=2,
        created_at=created_at,
        updated_at=created_at,
    )
    revision = KnowledgeRevision(
        record_id=record.id,
        revision=2,
        actor="owner",
        change_reason="legacy 0.1 snapshot",
        created_at=created_at,
        snapshot=record,
    )
    record_payload = record.model_dump_json()
    revision_payload = revision.model_dump_json()

    # These are the actual pre-workspace 0.1 layouts: no schema_migrations,
    # principal/workspace tables, workspace_id columns, or authorship registry.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TABLE owner_identity (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                password_hash TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO owner_identity(id, password_hash, updated_at)
               VALUES (1, 'legacy-01-password-hash', ?)""",
            (created_at.isoformat(),),
        )
        connection.execute(
            """CREATE TABLE auth_sessions (
                token_hash TEXT PRIMARY KEY,
                csrf_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO auth_sessions(
                   token_hash, csrf_hash, created_at, expires_at
               ) VALUES ('legacy-session', 'legacy-csrf', ?, '2099-01-01T00:00:00+00:00')""",
            (created_at.isoformat(),),
        )
        connection.execute(
            """CREATE TABLE knowledge (
                id TEXT PRIMARY KEY,
                visibility TEXT NOT NULL,
                created_at TEXT NOT NULL,
                payload TEXT NOT NULL
            )"""
        )
        connection.execute(
            """CREATE TABLE knowledge_revisions (
                record_id TEXT NOT NULL,
                revision INTEGER NOT NULL CHECK(revision >= 1),
                actor TEXT NOT NULL CHECK(actor IN ('owner', 'system')),
                change_reason TEXT NOT NULL,
                created_at TEXT NOT NULL,
                payload TEXT NOT NULL,
                PRIMARY KEY(record_id, revision)
            )"""
        )
        connection.execute(
            "INSERT INTO knowledge(id, visibility, created_at, payload) VALUES (?, ?, ?, ?)",
            (record.id, record.visibility, created_at.isoformat(), record_payload),
        )
        connection.execute(
            """INSERT INTO knowledge_revisions(
                   record_id, revision, actor, change_reason, created_at, payload
               ) VALUES (?, ?, ?, ?, ?, ?)""",
            (
                record.id,
                revision.revision,
                revision.actor,
                revision.change_reason,
                created_at.isoformat(),
                revision_payload,
            ),
        )
        assert connection.execute(
            "PRAGMA table_info(knowledge)"
        ).fetchall()[-1][1] == "payload"
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
        ).fetchone() is None

    # Interrupt the populated 0.1 backfill after its DDL and row attribution
    # have run. Earlier migration commits must remain durable, while migration 3
    # must leave no partial workspace columns, indexes, triggers, or authorship.
    original_migrations = schema_module._MIGRATIONS
    original_backfill = next(
        migration
        for version, _, migration in original_migrations
        if version == 3
    )

    def interrupted_backfill(connection):
        original_backfill(connection)
        raise RuntimeError("injected interruption during populated 0.1 backfill")

    monkeypatch.setattr(
        schema_module,
        "_MIGRATIONS",
        tuple(
            (version, name, interrupted_backfill if version == 3 else migration)
            for version, name, migration in original_migrations
        ),
    )
    with pytest.raises(
        RuntimeError, match="injected interruption during populated 0.1 backfill"
    ):
        create_app(str(database))

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 1"
        ).fetchone()[0] == "identity_and_workspace_primitives"
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 2"
        ).fetchone()[0] == "principal_scoped_credentials"
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 3"
        ).fetchone() is None
        assert "workspace_id" not in {
            row[1] for row in connection.execute("PRAGMA table_info(knowledge)")
        }
        assert connection.execute(
            "SELECT id, visibility, created_at, payload FROM knowledge"
        ).fetchall() == [
            (record.id, record.visibility, created_at.isoformat(), record_payload)
        ]
        assert connection.execute(
            "SELECT record_id, revision, actor, change_reason, created_at, payload "
            "FROM knowledge_revisions"
        ).fetchall() == [
            (
                record.id,
                revision.revision,
                revision.actor,
                revision.change_reason,
                created_at.isoformat(),
                revision_payload,
            )
        ]
        assert connection.execute(
            "SELECT password_hash FROM owner_identity WHERE id = 1"
        ).fetchone()[0] == "legacy-01-password-hash"
        assert connection.execute(
            "SELECT credential_hash FROM principal_credentials "
            "WHERE principal_id = ? AND credential_type = 'password'",
            (schema_module.OWNER_PRINCIPAL_ID,),
        ).fetchone()[0] == "legacy-01-password-hash"
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

    # Retry from the same 0.1 database. The failed migration is replayed once,
    # without changing legacy IDs, payloads, provenance, or revision history.
    monkeypatch.setattr(schema_module, "_MIGRATIONS", original_migrations)
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        latest_version = schema_module._MIGRATIONS[-1][0]
        assert schema_module.run_schema_migrations(connection) == latest_version

        migrated_record = connection.execute(
            "SELECT id, visibility, created_at, payload, workspace_id FROM knowledge"
        ).fetchone()
        assert tuple(migrated_record) == (
            record.id,
            record.visibility,
            created_at.isoformat(),
            record_payload,
            schema_module.OWNER_WORKSPACE_ID,
        )
        migrated_history = connection.execute(
            """SELECT record_id, revision, actor, change_reason, created_at,
                      payload, workspace_id
               FROM knowledge_revisions ORDER BY record_id, revision"""
        ).fetchall()
        assert [tuple(row) for row in migrated_history] == [
            (
                record.id,
                revision.revision,
                revision.actor,
                revision.change_reason,
                created_at.isoformat(),
                revision_payload,
                schema_module.OWNER_WORKSPACE_ID,
            )
        ]

        authorship = connection.execute(
            """SELECT workspace_id, actor_kind, actor_id, visibility
               FROM resource_authorship
               WHERE resource_type = 'knowledge' AND resource_id = ?""",
            (record.id,),
        ).fetchone()
        assert tuple(authorship) == (
            schema_module.OWNER_WORKSPACE_ID,
            "human",
            schema_module.OWNER_PRINCIPAL_ID,
            "personal_private",
        )
        revision_authorship = connection.execute(
            """SELECT workspace_id, actor_kind, actor_id
               FROM resource_authorship
               WHERE resource_type = 'knowledge_revisions'
                 AND resource_id = ?""",
            (f"{record.id}:{revision.revision}",),
        ).fetchone()
        assert tuple(revision_authorship) == (
            schema_module.OWNER_WORKSPACE_ID,
            "human",
            schema_module.OWNER_PRINCIPAL_ID,
        )

        credential = connection.execute(
            """SELECT credential_hash FROM principal_credentials
               WHERE principal_id = ? AND credential_type = 'password'""",
            (schema_module.OWNER_PRINCIPAL_ID,),
        ).fetchone()
        assert credential[0] == "legacy-01-password-hash"
        assert connection.execute("SELECT COUNT(*) FROM auth_sessions").fetchone()[0] == 0
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

        before_retry = _domain_table_snapshot(connection)
        assert schema_module.run_schema_migrations(connection) == latest_version
        assert _domain_table_snapshot(connection) == before_retry


def test_populated_01_database_migrates_without_rewriting_records_or_history(tmp_path):
    """Exercise migration from the pre-workspace 0.1 SQLite table shapes."""
    from datetime import UTC, datetime

    from humanity_os.models import KnowledgeRecord, KnowledgeRevision

    database = tmp_path / "populated-01-legacy.sqlite3"
    created_at = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)
    record = KnowledgeRecord(
        id="legacy-01-record",
        kind="claim",
        title="0.1 record",
        content="Preserve the original 0.1 payload byte-for-byte.",
        visibility="private",
        source_uri="https://example.test/legacy-01",
        revision=2,
        created_at=created_at,
        updated_at=created_at,
    )
    revision = KnowledgeRevision(
        record_id=record.id,
        revision=2,
        actor="owner",
        change_reason="legacy 0.1 snapshot",
        created_at=created_at,
        snapshot=record,
    )
    record_payload = record.model_dump_json()
    revision_payload = revision.model_dump_json()

    # These are the actual pre-workspace 0.1 layouts: no schema_migrations,
    # principal/workspace tables, workspace_id columns, or authorship registry.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TABLE owner_identity (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                password_hash TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO owner_identity(id, password_hash, updated_at)
               VALUES (1, 'legacy-01-password-hash', ?)""",
            (created_at.isoformat(),),
        )
        connection.execute(
            """CREATE TABLE auth_sessions (
                token_hash TEXT PRIMARY KEY,
                csrf_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO auth_sessions(
                   token_hash, csrf_hash, created_at, expires_at
               ) VALUES ('legacy-session', 'legacy-csrf', ?, '2099-01-01T00:00:00+00:00')""",
            (created_at.isoformat(),),
        )
        connection.execute(
            """CREATE TABLE knowledge (
                id TEXT PRIMARY KEY,
                visibility TEXT NOT NULL,
                created_at TEXT NOT NULL,
                payload TEXT NOT NULL
            )"""
        )
        connection.execute(
            """CREATE TABLE knowledge_revisions (
                record_id TEXT NOT NULL,
                revision INTEGER NOT NULL CHECK(revision >= 1),
                actor TEXT NOT NULL CHECK(actor IN ('owner', 'system')),
                change_reason TEXT NOT NULL,
                created_at TEXT NOT NULL,
                payload TEXT NOT NULL,
                PRIMARY KEY(record_id, revision)
            )"""
        )
        connection.execute(
            "INSERT INTO knowledge(id, visibility, created_at, payload) VALUES (?, ?, ?, ?)",
            (record.id, record.visibility, created_at.isoformat(), record_payload),
        )
        connection.execute(
            """INSERT INTO knowledge_revisions(
                   record_id, revision, actor, change_reason, created_at, payload
               ) VALUES (?, ?, ?, ?, ?, ?)""",
            (
                record.id,
                revision.revision,
                revision.actor,
                revision.change_reason,
                created_at.isoformat(),
                revision_payload,
            ),
        )
        assert connection.execute(
            "PRAGMA table_info(knowledge)"
        ).fetchall()[-1][1] == "payload"
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
        ).fetchone() is None

    # Current startup initializes stores, then applies the coordinated migrations.
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        latest_version = schema_module._MIGRATIONS[-1][0]
        assert schema_module.run_schema_migrations(connection) == latest_version

        migrated_record = connection.execute(
            "SELECT id, visibility, created_at, payload, workspace_id FROM knowledge"
        ).fetchone()
        assert tuple(migrated_record) == (
            record.id,
            record.visibility,
            created_at.isoformat(),
            record_payload,
            schema_module.OWNER_WORKSPACE_ID,
        )
        migrated_history = connection.execute(
            """SELECT record_id, revision, actor, change_reason, created_at,
                      payload, workspace_id
               FROM knowledge_revisions ORDER BY record_id, revision"""
        ).fetchall()
        assert [tuple(row) for row in migrated_history] == [
            (
                record.id,
                revision.revision,
                revision.actor,
                revision.change_reason,
                created_at.isoformat(),
                revision_payload,
                schema_module.OWNER_WORKSPACE_ID,
            )
        ]

        authorship = connection.execute(
            """SELECT workspace_id, actor_kind, actor_id, visibility
               FROM resource_authorship
               WHERE resource_type = 'knowledge' AND resource_id = ?""",
            (record.id,),
        ).fetchone()
        assert tuple(authorship) == (
            schema_module.OWNER_WORKSPACE_ID,
            "human",
            schema_module.OWNER_PRINCIPAL_ID,
            "personal_private",
        )
        revision_authorship = connection.execute(
            """SELECT workspace_id, actor_kind, actor_id
               FROM resource_authorship
               WHERE resource_type = 'knowledge_revisions'
                 AND resource_id = ?""",
            (f"{record.id}:{revision.revision}",),
        ).fetchone()
        assert tuple(revision_authorship) == (
            schema_module.OWNER_WORKSPACE_ID,
            "human",
            schema_module.OWNER_PRINCIPAL_ID,
        )

        credential = connection.execute(
            """SELECT credential_hash FROM principal_credentials
               WHERE principal_id = ? AND credential_type = 'password'""",
            (schema_module.OWNER_PRINCIPAL_ID,),
        ).fetchone()
        assert credential[0] == "legacy-01-password-hash"
        assert connection.execute("SELECT COUNT(*) FROM auth_sessions").fetchone()[0] == 0
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

        before_retry = _domain_table_snapshot(connection)
        assert schema_module.run_schema_migrations(connection) == latest_version
        assert _domain_table_snapshot(connection) == before_retry
