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
    migration_names = (
        "identity_and_workspace_primitives",
        "principal_scoped_credentials",
        "domain_workspace_ownership",
        "workspace_capability_grants",
        "resource_authorship_registry",
        "workspace_enrollment",
        "workspace_query_indexes",
        "active_human_owner_guard",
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
    monkeypatch.setattr(schema, "_MIGRATIONS", (*schema._MIGRATIONS, migration))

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
