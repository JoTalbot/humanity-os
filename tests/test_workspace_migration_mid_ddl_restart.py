"""Fault-injection coverage for migration rollback across a fresh connection."""
from __future__ import annotations

import sqlite3

_INDEXES = (
    "idx_memory_proposals_workspace_status_created",
    "idx_memory_items_workspace_status_updated",
    "idx_memory_events_workspace_time",
)


def _domain_table_snapshot(connection):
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


def _workspace_query_indexes(connection):
    return {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        )
        if row[0] in _INDEXES
    }


def test_workspace_query_index_migration_rolls_back_and_retries_after_reopen(
    tmp_path,
):
    import humanity_os.app as app_module
    import humanity_os.schema as schema_module

    database = tmp_path / "workspace-index-mid-ddl-restart.sqlite3"
    app_module.create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.execute("DELETE FROM schema_migrations WHERE version = 7")
        for index_name in _INDEXES:
            connection.execute(f'DROP INDEX IF EXISTS "{index_name}"')
        domain_before = _domain_table_snapshot(connection)

    # Inject a failure after the first index has been created. SQLite's
    # authorizer denies the second CREATE INDEX inside the migration's
    # BEGIN IMMEDIATE transaction.
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        denied_indexes = []

        def deny_second_index(action, object_name, table_name, database_name, source):
            if action == sqlite3.SQLITE_CREATE_INDEX:
                denied_indexes.append(object_name)
                if len(denied_indexes) == 2:
                    return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        connection.set_authorizer(deny_second_index)
        try:
            try:
                schema_module.run_schema_migrations(connection)
            except sqlite3.DatabaseError as exc:
                assert "not authorized" in str(exc).lower()
            else:
                raise AssertionError("the injected mid-DDL fault was not triggered")
        finally:
            connection.set_authorizer(None)

        assert denied_indexes == list(_INDEXES[:2])

    # Reopening models process restart. Neither the first index nor the
    # migration marker may survive the failed transaction.
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 7"
        ).fetchone() is None
        assert _workspace_query_indexes(connection) == set()
        assert _domain_table_snapshot(connection) == domain_before
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

        # A retry from a fresh connection must complete once and remain
        # idempotent on a second invocation.
        assert schema_module.run_schema_migrations(connection) == 11
        assert schema_module.run_schema_migrations(connection) == 11
        assert _workspace_query_indexes(connection) == set(_INDEXES)
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 7"
        ).fetchone()[0] == "workspace_query_indexes"
        assert _domain_table_snapshot(connection) == domain_before
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
