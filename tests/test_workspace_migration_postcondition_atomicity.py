""""Atomicity tests for validating a migration's postconditions before commit."""

import sqlite3

import pytest

import humanity_os.schema as schema_module
from humanity_os.app import create_app


def test_new_migration_postcondition_failure_rolls_back_ddl_and_marker(
    tmp_path, monkeypatch
):
    database = tmp_path / "migration-postcondition-atomicity.sqlite3"
    create_app(str(database))

    original_migrations = schema_module._MIGRATIONS
    original_migration = next(
        migration
        for version, _name, migration in original_migrations
        if version == 8
    )

    # Re-open migration 8 and its dependent later migration 11. Migration 8
    # recreates a trigger whose final definition is strengthened by migration 11.
    # Removing both markers lets the test isolate migration 8's own postcondition.
    with sqlite3.connect(database) as connection:
        connection.execute("DELETE FROM schema_migrations WHERE version = 8")
        connection.execute("DELETE FROM schema_migrations WHERE version = 11")

    def create_invalid_migration_result(connection):
        original_migration(connection)
        connection.execute(
            "CREATE TABLE migration_8_uncommitted_side_effect (id INTEGER)"
        )
        connection.execute(
            "DROP TRIGGER workspace_memberships_keep_owner_on_delete"
        )

    monkeypatch.setattr(
        schema_module,
        "_MIGRATIONS",
        tuple(
            (
                version,
                name,
                create_invalid_migration_result if version == 8 else migration,
            )
            for version, name, migration in original_migrations
        ),
    )

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        with pytest.raises(
            RuntimeError,
            match=(
                "Schema migration 8 postcondition failed: missing trigger "
                "workspace_memberships_keep_owner_on_delete"
            ),
        ):
            schema_module.run_schema_migrations(connection)

        # The migration's DDL and ledger marker must share the same transaction:
        # neither the intentionally-created table nor the marker may survive.
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 8"
        ).fetchone() is None
        assert connection.execute(
            """SELECT 1 FROM sqlite_master
               WHERE type = 'table'
                 AND name = 'migration_8_uncommitted_side_effect'"""
        ).fetchone() is None
        # The trigger existed before the attempted migration and must be restored
        # by SQLite's rollback of the DROP/CREATE sequence.
        assert connection.execute(
            """SELECT 1 FROM sqlite_master
               WHERE type = 'trigger'
                 AND name = 'workspace_memberships_keep_owner_on_delete'"""
        ).fetchone() is not None
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

    # Once the fault is removed, the same migration chain can be retried idempotently.
    monkeypatch.setattr(schema_module, "_MIGRATIONS", original_migrations)
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert schema_module.run_schema_migrations(connection) == 11
        assert schema_module.run_schema_migrations(connection) == 11
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 8"
        ).fetchone()[0] == "active_human_owner_guard"
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 11"
        ).fetchone()[0] == "active_human_owner_revocation_guard"
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
