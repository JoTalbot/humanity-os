from __future__ import annotations

import sqlite3

from humanity_os.schema import run_schema_migrations


def test_memory_query_index_migration_waits_for_deferred_workspace_columns():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        connection.executescript(
            """
            CREATE TABLE owner_identity (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                password_hash TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            INSERT INTO owner_identity(id, password_hash, updated_at)
            VALUES (1, 'legacy-hash', '2026-01-01T00:00:00+00:00');

            CREATE TABLE auth_sessions (
                token_hash TEXT PRIMARY KEY,
                csrf_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );

            -- These are legacy memory-store shapes: the domain stores exist,
            -- but migration 3 has not yet added workspace_id.
            CREATE TABLE memory_proposals (
                id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE memory_items (
                id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE memory_events (
                id TEXT PRIMARY KEY,
                occurred_at TEXT NOT NULL
            );
            """
        )

        # Migrations 1-2 initialize identity; migration 3 waits for the complete
        # domain catalog. Migration 7 must also wait rather than failing after
        # the independent later migrations have been applied.
        assert run_schema_migrations(connection) == 2
        applied_versions = {
            row["version"]
            for row in connection.execute(
                "SELECT version FROM schema_migrations"
            )
        }
        assert {1, 2, 4, 6, 8}.issubset(applied_versions)
        assert 3 not in applied_versions
        assert 5 not in applied_versions
        assert 7 not in applied_versions
        index_names = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
        }
        expected_indexes = {
            "idx_memory_proposals_workspace_status_created",
            "idx_memory_items_workspace_status_updated",
            "idx_memory_events_workspace_time",
        }
        assert expected_indexes.isdisjoint(index_names)

        # Simulate migration 3 having scoped the existing memory tables. A
        # retry must now apply migration 7 atomically and create every index.
        for table in ("memory_proposals", "memory_items", "memory_events"):
            connection.execute(
                f'ALTER TABLE "{table}" ADD COLUMN workspace_id TEXT NOT NULL '
                "DEFAULT 'workspace:local-owner'"
            )

        assert run_schema_migrations(connection) == 2
        applied_versions = {
            row["version"]
            for row in connection.execute(
                "SELECT version FROM schema_migrations"
            )
        }
        assert 7 in applied_versions
        index_names = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
        }
        assert expected_indexes.issubset(index_names)
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()
