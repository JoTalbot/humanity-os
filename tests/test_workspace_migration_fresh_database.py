import sqlite3

import humanity_os.schema as schema_module
from humanity_os.app import create_app


def test_fresh_database_applies_workspace_migrations_once_and_preserves_owner_baseline(
    tmp_path,
):
    database = tmp_path / "fresh-workspace-migrations.sqlite3"

    create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        expected = [(version, name) for version, name, _ in schema_module._MIGRATIONS]
        applied = [
            (row["version"], row["name"])
            for row in connection.execute(
                "SELECT version, name FROM schema_migrations ORDER BY version"
            )
        ]
        assert applied == expected
        assert schema_module.run_schema_migrations(connection) == expected[-1][0]

        ledger_before = [
            tuple(row)
            for row in connection.execute(
                "SELECT version, name, applied_at FROM schema_migrations ORDER BY version"
            )
        ]
        assert schema_module.run_schema_migrations(connection) == expected[-1][0]
        ledger_after = [
            tuple(row)
            for row in connection.execute(
                "SELECT version, name, applied_at FROM schema_migrations ORDER BY version"
            )
        ]
        assert ledger_after == ledger_before

        owner = connection.execute(
            """
            SELECT principal.id, principal.kind, principal.status,
                   workspace.id, workspace.kind, workspace.privacy_mode,
                   membership.id, membership.role, membership.status
            FROM principals AS principal
            JOIN workspace_memberships AS membership
              ON membership.principal_id = principal.id
            JOIN workspaces AS workspace
              ON workspace.id = membership.workspace_id
            WHERE principal.id = ?
              AND workspace.id = ?
            """,
            (schema_module.OWNER_PRINCIPAL_ID, schema_module.OWNER_WORKSPACE_ID),
        ).fetchone()
        assert owner is not None
        assert tuple(owner) == (
            schema_module.OWNER_PRINCIPAL_ID,
            "human",
            "active",
            schema_module.OWNER_WORKSPACE_ID,
            "personal",
            "private",
            "membership:local-owner",
            "owner",
            "active",
        )

        workspace_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(knowledge)")
        }
        assert "workspace_id" in workspace_columns
        assert connection.execute(
            "SELECT COUNT(*) FROM knowledge"
        ).fetchone()[0] == 0
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
