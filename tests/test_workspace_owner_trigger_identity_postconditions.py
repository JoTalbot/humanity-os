import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.schema import run_schema_migrations


def test_applied_owner_revocation_migration_rejects_unrelated_principal_join(
    tmp_path,
):
    database = tmp_path / "owner-revocation-identity-postcondition.sqlite3"
    create_app(str(database))

    trigger_name = "principals_keep_active_workspace_owner"
    with sqlite3.connect(database) as connection:
        trigger_sql = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name = ?",
            (trigger_name,),
        ).fetchone()[0]
        identity_join = "principal.id = membership.principal_id"
        assert identity_join in trigger_sql

        weakened_sql = trigger_sql.replace(identity_join, "1 = 1", 1)
        assert weakened_sql != trigger_sql
        connection.execute(f'DROP TRIGGER "{trigger_name}"')
        connection.execute(weakened_sql)

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        with pytest.raises(
            RuntimeError,
            match=(
                "Schema migration 11 postcondition failed: "
                "invalid trigger principals_keep_active_workspace_owner"
            ),
        ):
            run_schema_migrations(connection)
