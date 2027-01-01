import sqlite3

import pytest

import humanity_os.schema as schema_module
from humanity_os.app import create_app


def test_principal_credential_migration_rolls_back_and_retries_without_losing_hash(
    tmp_path, monkeypatch
):
    database = tmp_path / "principal-credential-migration-retry.sqlite3"
    create_app(str(database))

    legacy_hash = "legacy-owner-password-hash-preserved-on-retry"
    legacy_updated_at = "2026-01-02T03:04:05+00:00"
    with sqlite3.connect(database) as connection:
        # create_app initializes the legacy table but intentionally does not
        # create an owner credential until the owner completes setup.
        connection.execute(
            """INSERT INTO owner_identity(id, password_hash, updated_at)
               VALUES (1, ?, ?)""",
            (legacy_hash, legacy_updated_at),
        )
        # Recreate migration 2's pending state while leaving the legacy source intact.
        connection.execute("DELETE FROM schema_migrations WHERE version = 2")
        connection.execute("DROP TABLE principal_credentials")

    original_migrations = schema_module._MIGRATIONS
    original_migration = next(
        migration
        for version, _, migration in original_migrations
        if version == 2
    )

    def interrupted_credential_migration(connection):
        original_migration(connection)
        raise RuntimeError("injected interruption after credential transfer")

    monkeypatch.setattr(
        schema_module,
        "_MIGRATIONS",
        tuple(
            (
                version,
                name,
                interrupted_credential_migration if version == 2 else migration,
            )
            for version, name, migration in original_migrations
        ),
    )

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        with pytest.raises(RuntimeError, match="injected interruption"):
            schema_module.run_schema_migrations(connection)

    # The credential row and migration marker must roll back together.
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 2"
        ).fetchone() is None
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name = 'principal_credentials'"
        ).fetchone() is None
        assert connection.execute(
            "SELECT password_hash, updated_at FROM owner_identity WHERE id = 1"
        ).fetchone() == (legacy_hash, legacy_updated_at)

    monkeypatch.setattr(schema_module, "_MIGRATIONS", original_migrations)
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert schema_module.run_schema_migrations(connection) == 10
        credential = connection.execute(
            """SELECT credential_hash, created_at, updated_at, revoked_at
               FROM principal_credentials
               WHERE principal_id = ? AND credential_type = 'password'""",
            (schema_module.OWNER_PRINCIPAL_ID,),
        ).fetchone()
        assert tuple(credential) == (
            legacy_hash,
            legacy_updated_at,
            legacy_updated_at,
            None,
        )
        assert connection.execute(
            "SELECT COUNT(*) FROM principal_credentials "
            "WHERE principal_id = ? AND credential_type = 'password'",
            (schema_module.OWNER_PRINCIPAL_ID,),
        ).fetchone()[0] == 1
        assert schema_module.run_schema_migrations(connection) == 10
        assert connection.execute(
            "SELECT COUNT(*) FROM principal_credentials "
            "WHERE principal_id = ? AND credential_type = 'password'",
            (schema_module.OWNER_PRINCIPAL_ID,),
        ).fetchone()[0] == 1
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
