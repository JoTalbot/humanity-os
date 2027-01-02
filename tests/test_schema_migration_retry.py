"""Regression coverage for interrupted and retried SQLite schema migrations."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

import pytest

from humanity_os import schema


def test_interrupted_migration_rolls_back_schema_and_data_then_retries(
    tmp_path, monkeypatch
):
    database = tmp_path / "migration-retry.sqlite3"
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute(
        """CREATE TABLE schema_migrations (
               version INTEGER PRIMARY KEY,
               name TEXT NOT NULL,
               applied_at TEXT NOT NULL
           )"""
    )
    migration_names = tuple(
        f"fixture_migration_{version}" for version in range(1, 9)
    )
    applied_at = datetime.now(UTC).isoformat()
    connection.executemany(
        "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
        [
            (version, name, applied_at)
            for version, name in enumerate(migration_names, start=1)
        ],
    )
    connection.execute(
        "CREATE TABLE legacy_records (id TEXT PRIMARY KEY, payload TEXT NOT NULL)"
    )
    connection.execute(
        "INSERT INTO legacy_records(id, payload) VALUES ('record:1', 'original')"
    )
    connection.commit()

    def interrupted_migration(database_connection):
        database_connection.execute(
            "ALTER TABLE legacy_records ADD COLUMN workspace_id TEXT "
            "NOT NULL DEFAULT 'workspace:local-owner'"
        )
        database_connection.execute(
            "UPDATE legacy_records SET payload = 'partially-migrated'"
        )
        raise RuntimeError("simulated interruption after schema and data changes")

    migration = (
        9,
        "migration_retry_atomicity_regression",
        interrupted_migration,
    )
    fixture_migrations = tuple(
        (version, name, lambda _connection: None)
        for version, name in enumerate(migration_names, start=1)
    )
    monkeypatch.setattr(schema, "_MIGRATIONS", (*fixture_migrations, migration))

    try:
        with pytest.raises(RuntimeError, match="simulated interruption"):
            schema.run_schema_migrations(connection)

        columns_after_rollback = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(legacy_records)")
        }
        assert "workspace_id" not in columns_after_rollback
        rolled_back_rows = connection.execute(
            "SELECT id, payload FROM legacy_records"
        ).fetchall()
        assert [tuple(row) for row in rolled_back_rows] == [
            ("record:1", "original")
        ]
        assert connection.execute(
            "SELECT version FROM schema_migrations WHERE version = 9"
        ).fetchone() is None

        def retryable_migration(database_connection):
            database_connection.execute(
                "ALTER TABLE legacy_records ADD COLUMN workspace_id TEXT "
                "NOT NULL DEFAULT 'workspace:local-owner'"
            )
            database_connection.execute(
                "UPDATE legacy_records SET workspace_id = 'workspace:local-owner'"
            )

        monkeypatch.setattr(
            schema,
            "_MIGRATIONS",
            (*schema._MIGRATIONS[:-1], (9, migration[1], retryable_migration)),
        )

        assert schema.run_schema_migrations(connection) == 9

        migrated_row = connection.execute(
            "SELECT id, payload, workspace_id FROM legacy_records"
        ).fetchone()
        assert tuple(migrated_row) == (
            "record:1",
            "original",
            "workspace:local-owner",
        )
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 9"
        ).fetchone()["name"] == migration[1]
    finally:
        connection.close()



def test_committed_migration_is_not_replayed_after_later_migration_fails(
    tmp_path, monkeypatch
):
    """A fresh connection must resume after the last durable migration marker."""
    database = tmp_path / "migration-commit-boundary.sqlite3"
    first_calls = 0

    def first_migration(connection):
        nonlocal first_calls
        first_calls += 1
        connection.execute(
            "CREATE TABLE migrated_records (id TEXT PRIMARY KEY, payload TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO migrated_records(id, payload) VALUES ('record:1', 'preserved')"
        )

    def failing_second_migration(connection):
        connection.execute(
            "ALTER TABLE migrated_records ADD COLUMN migration_note TEXT"
        )
        raise RuntimeError("simulated failure in migration after durable commit")

    migrations = (
        (1, "durable_first_migration", first_migration),
        (2, "failing_second_migration", failing_second_migration),
    )
    monkeypatch.setattr(schema, "_MIGRATIONS", migrations)

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        with pytest.raises(RuntimeError, match="after durable commit"):
            schema.run_schema_migrations(connection)

    # Reopening models a process restart: migration 1 and its ledger marker
    # must be durable, while migration 2's partial DDL must be absent.
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert first_calls == 1
        assert [
            tuple(row)
            for row in connection.execute(
                "SELECT version, name FROM schema_migrations ORDER BY version"
            )
        ] == [(1, "durable_first_migration")]
        durable_first_applied_at = connection.execute(
            "SELECT applied_at FROM schema_migrations WHERE version = 1"
        ).fetchone()["applied_at"]
        assert [
            tuple(row)
            for row in connection.execute(
                "SELECT id, payload FROM migrated_records"
            )
        ] == [("record:1", "preserved")]
        columns = {
            row["name"] for row in connection.execute(
                "PRAGMA table_info(migrated_records)"
            )
        }
        assert "migration_note" not in columns

    def retry_second_migration(connection):
        connection.execute(
            "ALTER TABLE migrated_records ADD COLUMN migration_note TEXT"
        )
        connection.execute(
            "UPDATE migrated_records SET migration_note = 'retried'"
        )

    monkeypatch.setattr(
        schema,
        "_MIGRATIONS",
        (migrations[0], (2, migrations[1][1], retry_second_migration)),
    )
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert schema.run_schema_migrations(connection) == 2
        assert schema.run_schema_migrations(connection) == 2
        assert first_calls == 1
        assert [
            tuple(row)
            for row in connection.execute(
                "SELECT id, payload, migration_note FROM migrated_records"
            )
        ] == [("record:1", "preserved", "retried")]
        assert [
            tuple(row)
            for row in connection.execute(
                "SELECT version, name FROM schema_migrations ORDER BY version"
            )
        ] == [
            (1, "durable_first_migration"),
            (2, "failing_second_migration"),
        ]
        assert connection.execute(
            "SELECT applied_at FROM schema_migrations WHERE version = 1"
        ).fetchone()["applied_at"] == durable_first_applied_at


@pytest.mark.parametrize(
    ("version", "name", "applied_at", "expected_error"),
    [
        ("1", "known_migration", "2027-01-01T00:00:00+00:00", "Non-integer"),
        (99, "unknown_migration", "2027-01-01T00:00:00+00:00", "Unknown schema migration"),
        (1, "wrong_name", "2027-01-01T00:00:00+00:00", "name mismatch"),
        (1, "known_migration", "not-a-timestamp", "Invalid schema migration timestamp"),
        (1, "known_migration", "2027-01-01", "Invalid schema migration timestamp"),
        (1, "known_migration", "2027-01-01T00:00:00", "Invalid schema migration timestamp"),
        (None, "known_migration", "2027-01-01T00:00:00+00:00", "Non-integer"),
        (1, None, "2027-01-01T00:00:00+00:00", "name mismatch"),
        (1, "known_migration", None, "Invalid schema migration timestamp"),
    ],
)
def test_malformed_migration_ledger_fails_before_running_pending_migrations(
    tmp_path, monkeypatch, version, name, applied_at, expected_error
):
    """Invalid ledger markers must never be treated as completed or retried."""
    database = tmp_path / "malformed-migration-ledger.sqlite3"
    migration_calls = []

    def pending_migration(connection):
        migration_calls.append("ran")
        connection.execute("CREATE TABLE migration_side_effect (id INTEGER)")

    monkeypatch.setattr(
        schema, "_MIGRATIONS", ((1, "known_migration", pending_migration),)
    )

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        # Deliberately omit affinities and constraints so malformed SQLite
        # storage classes can be represented in this corruption fixture.
        connection.execute(
            "CREATE TABLE schema_migrations (version, name, applied_at)"
        )
        connection.execute(
            "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
            (version, name, applied_at),
        )

        with pytest.raises(RuntimeError, match=expected_error):
            schema.run_schema_migrations(connection)

        assert migration_calls == []
        assert connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name = 'migration_side_effect'"
        ).fetchone() is None
        assert tuple(
            connection.execute(
                "SELECT version, name, applied_at FROM schema_migrations"
            ).fetchone()
        ) == (version, name, applied_at)


def test_duplicate_migration_ledger_versions_fail_without_schema_side_effects(
    tmp_path, monkeypatch
):
    """Duplicate version markers are ambiguous and must fail before migration."""
    database = tmp_path / "duplicate-migration-ledger.sqlite3"
    migration_calls = []

    def pending_migration(connection):
        migration_calls.append("ran")
        connection.execute("CREATE TABLE migration_side_effect (id INTEGER)")

    monkeypatch.setattr(
        schema, "_MIGRATIONS", ((1, "known_migration", pending_migration),)
    )

    duplicate_rows = [
        (1, "known_migration", "2027-01-01T00:00:00+00:00"),
        (1, "known_migration", "2027-01-02T00:00:00+00:00"),
    ]
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        # Omit the primary key deliberately so the corrupted duplicate markers
        # can be represented exactly as found in a damaged legacy ledger.
        connection.execute(
            "CREATE TABLE schema_migrations (version, name, applied_at)"
        )
        connection.executemany(
            "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
            duplicate_rows,
        )

        with pytest.raises(RuntimeError, match="Duplicate schema migration version 1"):
            schema.run_schema_migrations(connection)

        assert migration_calls == []
        assert connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name = 'migration_side_effect'"
        ).fetchone() is None
        assert [
            tuple(row)
            for row in connection.execute(
                "SELECT version, name, applied_at FROM schema_migrations ORDER BY rowid"
            )
        ] == duplicate_rows



@pytest.mark.parametrize(
    "missing_column",
    ["version", "name", "applied_at"],
)
def test_malformed_migration_ledger_schema_fails_closed_without_repair(
    tmp_path, monkeypatch, missing_column
):
    """A partial ledger schema must be rejected, not silently rebuilt or migrated."""
    database = tmp_path / f"malformed-ledger-schema-{missing_column}.sqlite3"
    migration_calls = []

    def pending_migration(connection):
        migration_calls.append("ran")
        connection.execute("CREATE TABLE migration_side_effect (id INTEGER)")

    monkeypatch.setattr(
        schema, "_MIGRATIONS", ((1, "known_migration", pending_migration),)
    )
    columns = [column for column in ("version", "name", "applied_at")
               if column != missing_column]
    column_sql = ", ".join(columns)

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute(
            f"CREATE TABLE schema_migrations ({column_sql})"
        )
        original_schema = [
            tuple(row)
            for row in connection.execute("PRAGMA table_info(schema_migrations)")
        ]
        original_rows = connection.execute(
            "SELECT * FROM schema_migrations"
        ).fetchall()

        with pytest.raises(RuntimeError, match="Malformed schema migration ledger"):
            schema.run_schema_migrations(connection)

        assert migration_calls == []
        assert connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name = 'migration_side_effect'"
        ).fetchone() is None
        assert [
            tuple(row)
            for row in connection.execute("PRAGMA table_info(schema_migrations)")
        ] == original_schema
        assert connection.execute("SELECT * FROM schema_migrations").fetchall() == original_rows


def test_migration_ledger_allows_deferred_version_gaps_without_replaying_applied_rows(
    tmp_path, monkeypatch
):
    """A deferred earlier migration must not invalidate later durable markers."""
    database = tmp_path / "deferred-migration-ledger.sqlite3"
    migration_calls = []

    def first_migration(connection):
        migration_calls.append(1)
        connection.execute("CREATE TABLE first_migration_effect (id INTEGER)")

    def already_applied_migration(connection):
        migration_calls.append(2)

    def later_applied_migration(connection):
        migration_calls.append(3)

    monkeypatch.setattr(
        schema,
        "_MIGRATIONS",
        (
            (1, "first_migration", first_migration),
            (2, "already_applied_migration", already_applied_migration),
            (3, "later_applied_migration", later_applied_migration),
        ),
    )
    applied_at = "2027-01-01T00:00:00+00:00"

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute(
            """CREATE TABLE schema_migrations (
                   version INTEGER PRIMARY KEY,
                   name TEXT NOT NULL,
                   applied_at TEXT NOT NULL
               )"""
        )
        # Version 1 is deliberately absent: deferred migrations are supported,
        # so valid durable markers for later versions must remain authoritative.
        connection.executemany(
            "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
            [
                (3, "later_applied_migration", applied_at),
                (2, "already_applied_migration", applied_at),
            ],
        )
        # Persist the fixture before the migration runner opens its own
        # BEGIN IMMEDIATE transaction, matching a previously-used database.
        connection.commit()

        assert schema.run_schema_migrations(connection) == 3
        assert migration_calls == [1]
        assert [
            tuple(row)
            for row in connection.execute(
                "SELECT version, name, applied_at FROM schema_migrations ORDER BY version"
            )
        ] == [
            (1, "first_migration", connection.execute(
                "SELECT applied_at FROM schema_migrations WHERE version = 1"
            ).fetchone()["applied_at"]),
            (2, "already_applied_migration", applied_at),
            (3, "later_applied_migration", applied_at),
        ]
        assert connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name = 'first_migration_effect'"
        ).fetchone() is not None



@pytest.mark.parametrize("broken_table", schema._WORKSPACE_OWNERSHIP_TABLES)
def test_applied_workspace_ownership_marker_requires_every_table_postcondition(
    tmp_path, monkeypatch, broken_table
):
    """A durable v3 marker cannot hide a missing workspace ownership column."""
    database = tmp_path / f"false-v3-marker-{broken_table}.sqlite3"
    migration_calls = []

    def pending_migration(connection):
        migration_calls.append("ran")

    monkeypatch.setattr(
        schema,
        "_MIGRATIONS",
        ((3, "domain_workspace_ownership", pending_migration),),
    )
    applied_at = "2027-01-01T00:00:00+00:00"

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute(
            """CREATE TABLE schema_migrations (
                   version INTEGER PRIMARY KEY,
                   name TEXT NOT NULL,
                   applied_at TEXT NOT NULL
               )"""
        )
        connection.execute(
            "INSERT INTO schema_migrations(version, name, applied_at) VALUES (3, ?, ?)",
            ("domain_workspace_ownership", applied_at),
        )
        for table in schema._WORKSPACE_OWNERSHIP_TABLES:
            if table == broken_table:
                connection.execute(f'CREATE TABLE "{table}" (id TEXT PRIMARY KEY)')
            else:
                connection.execute(
                    f'CREATE TABLE "{table}" '
                    "(id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL)"
                )
        connection.commit()

        with pytest.raises(
            RuntimeError,
            match="Schema migration 3 postcondition failed",
        ):
            schema.run_schema_migrations(connection)

        assert migration_calls == []
        assert [
            tuple(row)
            for row in connection.execute(
                "SELECT version, name, applied_at FROM schema_migrations"
            )
        ] == [(3, "domain_workspace_ownership", applied_at)]
        columns = {
            row["name"] for row in connection.execute(
                f'PRAGMA table_info("{broken_table}")'
            )
        }
        assert "workspace_id" not in columns
        assert connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name = 'migration_side_effect'"
        ).fetchone() is None


def test_applied_workspace_ownership_marker_requires_every_domain_table(
    tmp_path, monkeypatch
):
    """A v3 marker is invalid when a required domain table is absent."""
    database = tmp_path / "false-v3-marker-missing-table.sqlite3"
    migration_calls = []

    def pending_migration(connection):
        migration_calls.append("ran")

    monkeypatch.setattr(
        schema,
        "_MIGRATIONS",
        ((3, "domain_workspace_ownership", pending_migration),),
    )
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute(
            """CREATE TABLE schema_migrations (
                   version INTEGER PRIMARY KEY,
                   name TEXT NOT NULL,
                   applied_at TEXT NOT NULL
               )"""
        )
        connection.execute(
            "INSERT INTO schema_migrations(version, name, applied_at) "
            "VALUES (3, 'domain_workspace_ownership', '2027-01-01T00:00:00+00:00')"
        )
        for table in schema._WORKSPACE_OWNERSHIP_TABLES[:-1]:
            connection.execute(
                f'CREATE TABLE "{table}" '
                "(id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL)"
            )
        connection.commit()

        with pytest.raises(
            RuntimeError,
            match="Schema migration 3 postcondition failed: missing table",
        ):
            schema.run_schema_migrations(connection)

        assert migration_calls == []
        assert connection.execute(
            "SELECT version FROM schema_migrations"
        ).fetchone()["version"] == 3


@pytest.mark.parametrize(
    "object_type,object_name",
    [
        ("index", "idx_knowledge_workspace_id"),
        ("index", "idx_document_chunks_workspace_document"),
        ("trigger", "validate_knowledge_workspace_insert"),
        ("trigger", "validate_knowledge_workspace_update"),
        ("trigger", "immutable_auth_audit_events_workspace_id"),
        ("trigger", "validate_knowledge_revisions_record_id_insert_workspace"),
        ("trigger", "validate_knowledge_conflicts_record_a_id_update_workspace"),
        ("trigger", "validate_document_sources_document_id_insert_workspace"),
        ("trigger", "validate_memory_proposals_source_chunk_id_update_workspace"),
        ("trigger", "validate_agent_events_run_id_insert_workspace"),
        ("trigger", "validate_claim_relations_target_claim_id_update_workspace"),
        ("trigger", "validate_memory_items_source_chunk_insert_workspace"),
        ("trigger", "validate_memory_items_source_chunk_update_workspace"),
        ("trigger", "workspaces_no_delete"),
        ("trigger", "workspaces_id_immutable"),
    ],
)
def test_applied_workspace_ownership_marker_requires_guard_artifacts(
    tmp_path, monkeypatch, object_type, object_name
):
    """A v3 marker cannot hide missing indexes or workspace integrity guards."""
    database = tmp_path / f"false-v3-marker-{object_name}.sqlite3"
    columns = (
        "id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, "
        "record_id TEXT, record_a_id TEXT, record_b_id TEXT, "
        "knowledge_id TEXT, document_id TEXT, source_document_id TEXT, "
        "source_chunk_id TEXT, proposal_id TEXT, memory_id TEXT, run_id TEXT, "
        "claim_id TEXT, source_claim_id TEXT, target_claim_id TEXT, ordinal INTEGER"
    )
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute(
            "CREATE TABLE workspaces (id TEXT PRIMARY KEY)"
        )
        for table in schema._WORKSPACE_OWNERSHIP_TABLES:
            connection.execute(f'CREATE TABLE "{table}" ({columns})')
        schema._migration_003_domain_workspace_ownership(connection)
        connection.execute(
            """CREATE TABLE schema_migrations (
                   version INTEGER PRIMARY KEY,
                   name TEXT NOT NULL,
                   applied_at TEXT NOT NULL
               )"""
        )
        connection.execute(
            """INSERT INTO schema_migrations(version, name, applied_at)
               VALUES (3, 'domain_workspace_ownership', '2027-01-01T00:00:00+00:00')"""
        )
        connection.execute(
            f'DROP {object_type.upper()} IF EXISTS "{object_name}"'
        )
        connection.commit()

        monkeypatch.setattr(
            schema,
            "_MIGRATIONS",
            ((3, "domain_workspace_ownership", lambda database_connection: None),),
        )
        with pytest.raises(
            RuntimeError,
            match=(
                "Schema migration 3 postcondition failed: "
                f"missing {object_type} {object_name}"
            ),
        ):
            schema.run_schema_migrations(connection)

@pytest.mark.parametrize(
    ("object_type", "object_name"),
    [
        ("table", "resource_authorship"),
        ("index", "idx_resource_authorship_scope"),
        ("trigger", "resource_authorship_actor_valid_insert"),
        ("trigger", "resource_authorship_actor_valid_update"),
        ("trigger", "resource_authorship_identity_immutable"),
    ],
)
def test_applied_resource_authorship_marker_requires_registry_artifacts(
    tmp_path, monkeypatch, object_type, object_name
):
    """A v5 marker cannot hide a missing authorship registry or its guards."""
    database = tmp_path / f"false-v5-marker-{object_name}.sqlite3"
    migration_calls = []
    monkeypatch.setattr(schema, "_RESOURCE_AUTHORSHIP_TABLES", ())

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("CREATE TABLE workspaces (id TEXT PRIMARY KEY)")
        connection.execute("CREATE TABLE principals (id TEXT PRIMARY KEY)")
        connection.execute("CREATE TABLE service_identities (id TEXT PRIMARY KEY)")
        assert schema._migration_005_resource_authorship(connection) is True
        connection.execute(
            """CREATE TABLE schema_migrations (
                   version INTEGER PRIMARY KEY,
                   name TEXT NOT NULL,
                   applied_at TEXT NOT NULL
               )"""
        )
        connection.execute(
            """INSERT INTO schema_migrations(version, name, applied_at)
               VALUES (5, 'resource_authorship_registry', '2027-01-01T00:00:00+00:00')"""
        )
        connection.execute(
            f'DROP {object_type.upper()} IF EXISTS "{object_name}"'
        )
        connection.commit()

        def pending_migration(database_connection):
            migration_calls.append("ran")

        monkeypatch.setattr(
            schema,
            "_MIGRATIONS",
            ((5, "resource_authorship_registry", pending_migration),),
        )
        with pytest.raises(
            RuntimeError,
            match=(
                "Schema migration 5 postcondition failed: "
                f"missing {object_type} {object_name}"
            ),
        ):
            schema.run_schema_migrations(connection)

        assert migration_calls == []
        assert [
            tuple(row)
            for row in connection.execute(
                "SELECT version, name FROM schema_migrations"
            )
        ] == [(5, "resource_authorship_registry")]


@pytest.mark.parametrize(
    ("corruption", "replacement_sql"),
    [
        (
            "wrong-column-order",
            ("CREATE INDEX idx_resource_authorship_scope ON "
             "resource_authorship(actor_kind, workspace_id, actor_id, visibility)"),
        ),
        (
            "unique",
            ("CREATE UNIQUE INDEX idx_resource_authorship_scope ON "
             "resource_authorship(workspace_id, actor_kind, actor_id, visibility)"),
        ),
        (
            "partial",
            ("CREATE INDEX idx_resource_authorship_scope ON "
             "resource_authorship(workspace_id, actor_kind, actor_id, visibility) "
             "WHERE visibility = 'workspace'"),
        ),
        (
            "wrong-table",
            ("CREATE TABLE wrong_index_target ("
             "workspace_id TEXT, actor_kind TEXT, actor_id TEXT, visibility TEXT)"),
        ),
    ],
)
def test_applied_resource_authorship_marker_rejects_malformed_scope_index(
    tmp_path, monkeypatch, corruption, replacement_sql
):
    """A v5 marker requires the exact non-unique, full scope-index contract."""
    database = tmp_path / f"false-v5-scope-index-{corruption}.sqlite3"
    migration_calls = []
    monkeypatch.setattr(schema, "_RESOURCE_AUTHORSHIP_TABLES", ())

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("CREATE TABLE workspaces (id TEXT PRIMARY KEY)")
        connection.execute("CREATE TABLE principals (id TEXT PRIMARY KEY)")
        connection.execute("CREATE TABLE service_identities (id TEXT PRIMARY KEY)")
        assert schema._migration_005_resource_authorship(connection) is True
        connection.execute(
            """CREATE TABLE schema_migrations (
                   version INTEGER PRIMARY KEY,
                   name TEXT NOT NULL,
                   applied_at TEXT NOT NULL
               )"""
        )
        connection.execute(
            """INSERT INTO schema_migrations(version, name, applied_at)
               VALUES (5, 'resource_authorship_registry', '2027-01-01T00:00:00+00:00')"""
        )
        connection.execute("DROP INDEX idx_resource_authorship_scope")
        if corruption == "wrong-table":
            connection.execute(replacement_sql)
            connection.execute(
                "CREATE INDEX idx_resource_authorship_scope ON "
                "wrong_index_target(workspace_id, actor_kind, actor_id, visibility)"
            )
        else:
            connection.execute(replacement_sql)
        connection.commit()

        def pending_migration(database_connection):
            migration_calls.append("ran")

        monkeypatch.setattr(
            schema,
            "_MIGRATIONS",
            ((5, "resource_authorship_registry", pending_migration),),
        )
        with pytest.raises(
            RuntimeError,
            match=(
                "Schema migration 5 postcondition failed: "
                "invalid index idx_resource_authorship_scope"
            ),
        ):
            schema.run_schema_migrations(connection)

        assert migration_calls == []
        assert connection.execute(
            "SELECT version, name FROM schema_migrations"
        ).fetchall()[0]["version"] == 5



@pytest.mark.parametrize(
    "index_name,wrong_columns",
    [
        ("idx_knowledge_workspace_id", "id"),
        ("idx_document_chunks_workspace_document", "document_id, workspace_id"),
    ],
)
def test_applied_workspace_ownership_marker_rejects_malformed_same_name_indexes(
    tmp_path, monkeypatch, index_name, wrong_columns
):
    """A v3 marker cannot rely on an index name with the wrong column contract."""
    database = tmp_path / f"false-v3-index-{index_name}.sqlite3"
    columns = (
        "id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, "
        "record_id TEXT, record_a_id TEXT, record_b_id TEXT, "
        "knowledge_id TEXT, document_id TEXT, source_document_id TEXT, "
        "source_chunk_id TEXT, proposal_id TEXT, memory_id TEXT, run_id TEXT, "
        "claim_id TEXT, source_claim_id TEXT, target_claim_id TEXT, ordinal INTEGER"
    )
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("CREATE TABLE workspaces (id TEXT PRIMARY KEY)")
        for table in schema._WORKSPACE_OWNERSHIP_TABLES:
            connection.execute(f'CREATE TABLE "{table}" ({columns})')
        schema._migration_003_domain_workspace_ownership(connection)
        connection.execute(
            """CREATE TABLE schema_migrations (
                   version INTEGER PRIMARY KEY,
                   name TEXT NOT NULL,
                   applied_at TEXT NOT NULL
               )"""
        )
        connection.execute(
            """INSERT INTO schema_migrations(version, name, applied_at)
               VALUES (3, 'domain_workspace_ownership', '2027-01-01T00:00:00+00:00')"""
        )
        connection.execute(f'DROP INDEX "{index_name}"')
        connection.execute(
            f'CREATE INDEX "{index_name}" ON '
            f'{"document_chunks" if index_name == "idx_document_chunks_workspace_document" else "knowledge"}'
            f'({wrong_columns})'
        )
        connection.commit()

        monkeypatch.setattr(
            schema,
            "_MIGRATIONS",
            ((3, "domain_workspace_ownership", lambda _connection: None),),
        )
        with pytest.raises(
            RuntimeError,
            match=(
                "Schema migration 3 postcondition failed: "
                f"invalid index {index_name} columns"
            ),
        ):
            schema.run_schema_migrations(connection)

        assert tuple(
            row["name"]
            for row in connection.execute(f'PRAGMA index_info("{index_name}")')
        ) == tuple(part.strip() for part in wrong_columns.split(","))
        assert connection.execute(
            "SELECT version, name FROM schema_migrations"
        ).fetchall()[0]["version"] == 3


@pytest.mark.parametrize(
    "trigger_name,trigger_sql",
    [
        (
            "validate_knowledge_revisions_record_id_insert_workspace",
            ("CREATE TRIGGER validate_knowledge_revisions_record_id_insert_workspace "
            "BEFORE INSERT ON knowledge_revisions BEGIN SELECT 1; END"),
        ),
        (
            "immutable_knowledge_workspace_id",
            ("CREATE TRIGGER immutable_knowledge_workspace_id "
            "BEFORE UPDATE OF workspace_id ON knowledge BEGIN SELECT 1; END"),
        ),
        (
            "workspaces_no_delete",
            ("CREATE TRIGGER workspaces_no_delete "
            "BEFORE DELETE ON workspaces BEGIN SELECT 1; END"),
        ),
        (
            "resource_authorship_actor_valid_insert",
            ("CREATE TRIGGER resource_authorship_actor_valid_insert "
            "BEFORE INSERT ON resource_authorship BEGIN SELECT 1; END"),
        ),
    ],
)
def test_migration_postcondition_rejects_noop_trigger_with_expected_name(
    trigger_name, trigger_sql
):
    """A trigger name alone cannot prove its authorization guard is intact."""
    with sqlite3.connect(":memory:") as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("CREATE TABLE workspaces (id TEXT PRIMARY KEY)")
        connection.execute(
            "CREATE TABLE knowledge (id TEXT PRIMARY KEY, workspace_id TEXT)"
        )
        connection.execute(
            "CREATE TABLE knowledge_revisions (id TEXT PRIMARY KEY, workspace_id TEXT)"
        )
        connection.execute(
            """CREATE TABLE resource_authorship (
                   resource_type TEXT, resource_id TEXT, workspace_id TEXT,
                   actor_kind TEXT, actor_id TEXT, created_at TEXT
               )"""
        )
        connection.execute("CREATE TABLE principals (id TEXT PRIMARY KEY)")
        connection.execute("CREATE TABLE service_identities (id TEXT PRIMARY KEY)")
        connection.execute(trigger_sql)
        migration_version = 5 if trigger_name.startswith("resource_authorship") else 3
        with pytest.raises(
            RuntimeError,
            match=(
                rf"Schema migration {migration_version} postcondition failed: "
                rf"invalid trigger {trigger_name}"
            ),
        ):
            schema._validate_trigger_postcondition(
                connection, migration_version, trigger_name
            )

@pytest.mark.parametrize(
    "trigger_name",
    [
        "resource_authorship_actor_valid_insert",
        "resource_authorship_actor_valid_update",
    ],
)
def test_resource_authorship_postcondition_rejects_inverted_actor_existence_guard(
    monkeypatch, trigger_name
):
    """An applied v5 marker cannot accept an actor trigger with inverted EXISTS."""
    monkeypatch.setattr(schema, "_RESOURCE_AUTHORSHIP_TABLES", ())
    with sqlite3.connect(":memory:") as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("CREATE TABLE workspaces (id TEXT PRIMARY KEY)")
        connection.execute("CREATE TABLE principals (id TEXT PRIMARY KEY)")
        connection.execute("CREATE TABLE service_identities (id TEXT PRIMARY KEY)")
        assert schema._migration_005_resource_authorship(connection) is True

        original_sql = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name = ?",
            (trigger_name,),
        ).fetchone()["sql"]
        connection.execute(f'DROP TRIGGER "{trigger_name}"')
        connection.execute(original_sql.replace("NOT EXISTS", "EXISTS"))

        with pytest.raises(
            RuntimeError,
            match=(
                "Schema migration 5 postcondition failed: "
                f"invalid trigger {trigger_name}"
            ),
        ):
            schema._validate_trigger_postcondition(connection, 5, trigger_name)

