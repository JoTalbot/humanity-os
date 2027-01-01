from __future__ import annotations

import sqlite3

from humanity_os.app import create_app
from humanity_os.auth import AuthStore


def test_memory_query_indexes_lead_with_workspace_scope(tmp_path):
    database = tmp_path / "memory-indexes.sqlite3"
    create_app(str(database))

    expected = {
        "idx_memory_proposals_workspace_status_created": [
            "workspace_id", "status", "created_at", "id",
        ],
        "idx_memory_items_workspace_status_updated": [
            "workspace_id", "status", "updated_at", "id",
        ],
        "idx_memory_events_workspace_time": [
            "workspace_id", "occurred_at", "id",
        ],
    }
    with sqlite3.connect(database) as connection:
        for index_name, expected_columns in expected.items():
            columns = [
                row[2]
                for row in connection.execute(
                    f"PRAGMA index_info('{index_name}')"
                ).fetchall()
            ]
            assert columns == expected_columns, index_name


def test_existing_workspace_database_receives_memory_indexes_on_upgrade(tmp_path):
    database = tmp_path / "existing-memory-indexes.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.execute("DROP INDEX idx_memory_proposals_workspace_status_created")
        connection.execute("DROP INDEX idx_memory_items_workspace_status_updated")
        connection.execute("DROP INDEX idx_memory_events_workspace_time")
        connection.execute("DELETE FROM schema_migrations WHERE version = 7")

    AuthStore(database)

    with sqlite3.connect(database) as connection:
        versions = connection.execute(
            "SELECT MAX(version) FROM schema_migrations"
        ).fetchone()[0]
        indexes = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
        }

    assert versions == 10
    assert {
        "idx_memory_proposals_workspace_status_created",
        "idx_memory_items_workspace_status_updated",
        "idx_memory_events_workspace_time",
    }.issubset(indexes)
