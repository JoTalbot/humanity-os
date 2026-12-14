from __future__ import annotations

import sqlite3

from humanity_os.app import create_app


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
