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
        assert "idx_memory_proposals_workspace_status_created" not in created_indexes
        assert "idx_memory_items_workspace_status_updated" not in created_indexes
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
        assert "idx_memory_proposals_workspace_status_created" not in created_indexes
        assert "idx_memory_items_workspace_status_updated" not in created_indexes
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
        assert "idx_memory_items_workspace_status_updated" not in created_indexes
        assert "idx_memory_events_workspace_time" not in created_indexes

        # Once the malformed object is removed, retry must install the complete
        # expected index set and record the migration exactly once.
        connection.execute(f'DROP INDEX "{malformed_index}"')
        assert run_schema_migrations(connection) == 8
        assert run_schema_migrations(connection) == 8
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
