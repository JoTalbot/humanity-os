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
