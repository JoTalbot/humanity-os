"""Regression tests for atomic workspace query-index preflight."""

import sqlite3

import pytest

from humanity_os.schema import _migration_007_workspace_query_indexes


def test_workspace_query_index_preflight_creates_no_partial_indexes_on_bad_catalog():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        connection.executescript(
            """
            CREATE TABLE memory_proposals (
                id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE memory_items (
                id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                status TEXT NOT NULL
                -- Deliberately missing updated_at.
            );
            CREATE TABLE memory_events (
                id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                occurred_at TEXT NOT NULL
            );
            """
        )

        with pytest.raises(
            RuntimeError,
            match="Cannot create workspace query index "
            "idx_memory_items_workspace_status_updated",
        ):
            _migration_007_workspace_query_indexes(connection)

        # The first valid table must not receive its index before the later
        # malformed table is discovered during the all-table preflight.
        created_indexes = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
        }
        assert "idx_memory_proposals_workspace_status_created" not in created_indexes
        assert "idx_memory_items_workspace_status_updated" not in created_indexes
        assert "idx_memory_events_workspace_time" not in created_indexes
    finally:
        connection.close()


def test_workspace_query_index_preflight_defers_legacy_table_without_workspace_id():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        connection.executescript(
            """
            CREATE TABLE memory_proposals (
                id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE memory_items (
                id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                updated_at TEXT NOT NULL
                -- Deliberately missing workspace_id (legacy schema).
            );
            CREATE TABLE memory_events (
                id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                occurred_at TEXT NOT NULL
            );
            """
        )

        assert _migration_007_workspace_query_indexes(connection) is False

        created_indexes = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
        }
        assert "idx_memory_proposals_workspace_status_created" not in created_indexes
        assert "idx_memory_items_workspace_status_updated" not in created_indexes
        assert "idx_memory_events_workspace_time" not in created_indexes
    finally:
        connection.close()


@pytest.mark.parametrize("missing_table", ["memory_proposals", "memory_items", "memory_events"])
def test_workspace_query_index_preflight_defers_until_every_store_exists_then_retries(missing_table):
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        table_definitions = {
            "memory_proposals": """CREATE TABLE memory_proposals (
                id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL
            )""",
            "memory_items": """CREATE TABLE memory_items (
                id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                status TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )""",
            "memory_events": """CREATE TABLE memory_events (
                id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                occurred_at TEXT NOT NULL
            )""",
        }
        for table_name, statement in table_definitions.items():
            if table_name != missing_table:
                connection.execute(statement)

        assert _migration_007_workspace_query_indexes(connection) is False
        target_indexes = {
            "idx_memory_proposals_workspace_status_created",
            "idx_memory_items_workspace_status_updated",
            "idx_memory_events_workspace_time",
        }
        created_indexes = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
        }
        assert not target_indexes.intersection(created_indexes)

        # A later retry after the missing store is initialized must create
        # the complete index set rather than leaving a partial schema.
        connection.execute(table_definitions[missing_table])
        assert _migration_007_workspace_query_indexes(connection) is True
        created_indexes = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
        }
        assert {
            "idx_memory_proposals_workspace_status_created",
            "idx_memory_items_workspace_status_updated",
            "idx_memory_events_workspace_time",
        }.issubset(created_indexes)
    finally:
        connection.close()


def test_workspace_query_index_migration_rejects_misdefined_existing_index_atomically(
    tmp_path,
):
    from humanity_os.app import create_app
    from humanity_os.schema import run_schema_migrations

    database = tmp_path / "misdefined-workspace-index.sqlite3"
    create_app(str(database))
    malformed_index = "idx_memory_events_workspace_time"

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("DELETE FROM schema_migrations WHERE version = 7")
        for index_name in (
            "idx_memory_proposals_workspace_status_created",
            "idx_memory_items_workspace_status_updated",
            "idx_memory_events_workspace_time",
        ):
            connection.execute(f'DROP INDEX IF EXISTS "{index_name}"')
        # Malform the third index so the migration creates the first two
        # valid indexes before discovering the existing same-name mismatch.
        # CREATE INDEX IF NOT EXISTS would otherwise silently accept it.
        connection.execute(
            f'CREATE INDEX "{malformed_index}" '
            "ON memory_events(occurred_at DESC, workspace_id, id DESC)"
        )
        connection.commit()

        with pytest.raises(
            RuntimeError,
            match=f"Cannot verify workspace query index {malformed_index}",
        ):
            run_schema_migrations(connection)

        # The migration transaction must roll back the two valid indexes it
        # created before encountering the pre-existing malformed final index.
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 7"
        ).fetchone() is None
        created_indexes = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
        }
        assert malformed_index in created_indexes
        assert "idx_memory_proposals_workspace_status_created" not in created_indexes
        assert "idx_memory_items_workspace_status_updated" not in created_indexes

        # Once the malformed object is removed, retry must install the complete
        # expected index set and record the migration exactly once.
        connection.execute(f'DROP INDEX "{malformed_index}"')
        assert run_schema_migrations(connection) == 10
        assert run_schema_migrations(connection) == 10
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 7"
        ).fetchone()[0] == "workspace_query_indexes"
        assert {
            "idx_memory_proposals_workspace_status_created",
            "idx_memory_items_workspace_status_updated",
            "idx_memory_events_workspace_time",
        }.issubset(
            {
                row["name"]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'index'"
                )
            }
        )



def test_workspace_query_index_migration_rolls_back_mid_ddl_and_retries_after_reopen(
    tmp_path,
):
    from humanity_os.app import create_app
    from humanity_os.schema import _MIGRATIONS, run_schema_migrations

    database = tmp_path / "workspace-index-mid-ddl-restart.sqlite3"
    create_app(str(database))

    index_names = (
        "idx_memory_proposals_workspace_status_created",
        "idx_memory_items_workspace_status_updated",
        "idx_memory_events_workspace_time",
    )

    def domain_snapshot(connection):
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
            snapshot[table_name] = tuple(
                sorted((tuple(row) for row in rows), key=repr)
            )
        return snapshot

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("DELETE FROM schema_migrations WHERE version = 7")
        for index_name in index_names:
            connection.execute(f'DROP INDEX IF EXISTS "{index_name}"')
        domain_before = domain_snapshot(connection)

    # Fail after the first index has been created, while migration 7's
    # BEGIN IMMEDIATE transaction is still active.
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        attempted_indexes = []

        def deny_second_index(
            action, object_name, table_name, database_name, source
        ):
            if action == sqlite3.SQLITE_CREATE_INDEX:
                attempted_indexes.append(object_name)
                if len(attempted_indexes) == 2:
                    return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        connection.set_authorizer(deny_second_index)
        try:
            with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
                run_schema_migrations(connection)
        finally:
            connection.set_authorizer(None)

        assert attempted_indexes == list(index_names[:2])

    # A fresh connection models process restart: neither partial DDL nor the
    # migration marker may survive the failed transaction.
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 7"
        ).fetchone() is None
        created_indexes = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
        }
        assert not set(index_names).intersection(created_indexes)
        assert domain_snapshot(connection) == domain_before
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

        latest_version = _MIGRATIONS[-1][0]
        assert run_schema_migrations(connection) == latest_version
        assert run_schema_migrations(connection) == latest_version
        created_indexes = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
        }
        assert set(index_names).issubset(created_indexes)
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 7"
        ).fetchone()[0] == "workspace_query_indexes"
        assert domain_snapshot(connection) == domain_before
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_workspace_query_index_migration_rolls_back_when_ledger_write_fails(tmp_path):
    from humanity_os.app import create_app
    from humanity_os.schema import _MIGRATIONS, run_schema_migrations

    database = tmp_path / "workspace-index-ledger-write-failure.sqlite3"
    create_app(str(database))
    index_names = {
        "idx_memory_proposals_workspace_status_created",
        "idx_memory_items_workspace_status_updated",
        "idx_memory_events_workspace_time",
    }

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("DELETE FROM schema_migrations WHERE version = 7")
        for index_name in index_names:
            connection.execute(f'DROP INDEX IF EXISTS "{index_name}"')

        # Let every index be created, then fail at the final ledger write.
        # This exercises the other side of the migration's atomicity boundary.
        def deny_migration_ledger_insert(
            action, object_name, table_name, database_name, source
        ):
            if action == sqlite3.SQLITE_INSERT and object_name == "schema_migrations":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        connection.set_authorizer(deny_migration_ledger_insert)
        try:
            with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
                run_schema_migrations(connection)
        finally:
            connection.set_authorizer(None)

    # Verify rollback from a new connection, then retry as a restarted process.
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 7"
        ).fetchone() is None
        created_indexes = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
        }
        assert not index_names.intersection(created_indexes)
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

        latest_version = _MIGRATIONS[-1][0]
        assert run_schema_migrations(connection) == latest_version
        assert run_schema_migrations(connection) == latest_version
        created_indexes = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
        }
        assert index_names.issubset(created_indexes)
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 7"
        ).fetchone()[0] == "workspace_query_indexes"
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
