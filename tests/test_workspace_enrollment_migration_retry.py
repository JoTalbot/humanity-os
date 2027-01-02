import sqlite3

import pytest

import humanity_os.schema as schema_module
from humanity_os.app import create_app


def _existing_table_snapshot(connection):
    tables = connection.execute(
        """SELECT name FROM sqlite_master
           WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
             AND name NOT IN (
                 'schema_migrations', 'principal_handles', 'workspace_invitations'
             )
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


def test_workspace_enrollment_migration_rolls_back_and_retries_atomically(
    tmp_path, monkeypatch
):
    database = tmp_path / "workspace-enrollment-migration-retry.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.execute("DELETE FROM schema_migrations WHERE version = 6")
        connection.execute("DROP INDEX IF EXISTS idx_workspace_invitations_pending")
        connection.execute("DROP TABLE workspace_invitations")
        connection.execute("DROP TABLE principal_handles")
        before = _existing_table_snapshot(connection)

    original_migrations = schema_module._MIGRATIONS
    original_migration = next(
        migration
        for version, _, migration in original_migrations
        if version == 6
    )

    def interrupted_enrollment_migration(connection):
        original_migration(connection)
        raise RuntimeError("injected interruption after enrollment schema creation")

    monkeypatch.setattr(
        schema_module,
        "_MIGRATIONS",
        tuple(
            (
                version,
                name,
                interrupted_enrollment_migration if version == 6 else migration,
            )
            for version, name, migration in original_migrations
        ),
    )

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        with pytest.raises(RuntimeError, match="injected interruption"):
            schema_module.run_schema_migrations(connection)

    # DDL and the version marker must roll back together; prior rows stay intact.
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 6"
        ).fetchone() is None
        for table in ("principal_handles", "workspace_invitations"):
            assert connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                (table,),
            ).fetchone() is None
        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'index' "
            "AND name = 'idx_workspace_invitations_pending'"
        ).fetchone() is None
        assert _existing_table_snapshot(connection) == before
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

    # A subsequent startup retries migration 6 and is idempotent.
    monkeypatch.setattr(schema_module, "_MIGRATIONS", original_migrations)
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert schema_module.run_schema_migrations(connection) == 10
        assert schema_module.run_schema_migrations(connection) == 10
        assert _existing_table_snapshot(connection) == before
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 6"
        ).fetchone()[0] == "workspace_enrollment"
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
