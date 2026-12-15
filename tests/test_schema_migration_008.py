import sqlite3

from humanity_os.schema import _migration_008_immutable_resource_workspace_ownership


def test_immutable_workspace_migration_waits_for_all_domain_tables():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute(
        "CREATE TABLE knowledge (id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL)"
    )

    assert _migration_008_immutable_resource_workspace_ownership(connection) is False
    triggers = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'trigger'"
    ).fetchall()
    assert triggers == []
