import sqlite3

import pytest

import humanity_os.schema as schema_module
from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


@pytest.mark.parametrize(
    ("statement", "target_id"),
    (
        ("DELETE FROM workspace_memberships WHERE id = ?", "membership:local-owner"),
        (
            "UPDATE workspace_memberships SET role = 'admin' WHERE id = ?",
            "membership:local-owner",
        ),
        ("UPDATE principals SET status = 'suspended' WHERE id = ?", OWNER_PRINCIPAL_ID),
    ),
)
def test_schema_upgrade_owner_triggers_ignore_suspended_owner_principals(
    tmp_path, statement, target_id
):
    database = tmp_path / "owner-trigger-principal-status.sqlite3"
    create_app(str(database))

    # Construct the v7 state: a second owner membership is active, but its
    # principal has been suspended. It must not satisfy the active-owner guard.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (
                   'principal:suspended-owner', 'human', 'Suspended owner',
                   'active', '2026-12-31T00:00:00+00:00'
               )"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:suspended-owner', ?, 'principal:suspended-owner',
                   'owner', 'active', '2026-12-31T00:00:00+00:00'
               )""",
            (OWNER_WORKSPACE_ID,),
        )
        connection.execute(
            "UPDATE principals SET status = 'suspended' WHERE id = 'principal:suspended-owner'"
        )

        # Recreate the old v7 triggers to exercise the actual upgrade migration.
        connection.execute("DROP TRIGGER workspace_memberships_keep_owner_on_delete")
        connection.execute("DROP TRIGGER workspace_memberships_keep_owner_on_update")
        connection.execute("DROP TRIGGER principals_keep_active_workspace_owner")
        connection.execute(
            """CREATE TRIGGER workspace_memberships_keep_owner_on_delete
               BEFORE DELETE ON workspace_memberships
               WHEN OLD.role = 'owner' AND OLD.status = 'active'
                 AND NOT EXISTS (
                   SELECT 1 FROM workspace_memberships
                   WHERE workspace_id = OLD.workspace_id AND role = 'owner'
                     AND status = 'active' AND id != OLD.id
                 )
               BEGIN SELECT RAISE(ABORT, 'workspace must retain an active owner'); END"""
        )
        connection.execute(
            """CREATE TRIGGER workspace_memberships_keep_owner_on_update
               BEFORE UPDATE OF role, status, workspace_id ON workspace_memberships
               WHEN OLD.role = 'owner' AND OLD.status = 'active'
                 AND NOT EXISTS (
                   SELECT 1 FROM workspace_memberships
                   WHERE workspace_id = OLD.workspace_id AND role = 'owner'
                     AND status = 'active' AND id != OLD.id
                 )
                 AND (NEW.role != 'owner' OR NEW.status != 'active'
                      OR NEW.workspace_id != OLD.workspace_id)
               BEGIN SELECT RAISE(ABORT, 'workspace must retain an active owner'); END"""
        )
        connection.execute("DELETE FROM schema_migrations WHERE version = 8")

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert schema_module.run_schema_migrations(connection) == 10
        migration = connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 8"
        ).fetchone()
        assert migration["name"] == "active_human_owner_guard"

    with pytest.raises(
        sqlite3.IntegrityError, match="workspace must retain an active owner"
    ), sqlite3.connect(database) as connection:
        connection.execute(statement, (target_id,))

    with sqlite3.connect(database) as connection:
        owner = connection.execute(
            """SELECT role, status FROM workspace_memberships
               WHERE id = 'membership:local-owner'"""
        ).fetchone()
        owner_principal_status = connection.execute(
            "SELECT status FROM principals WHERE id = ?",
            (OWNER_PRINCIPAL_ID,),
        ).fetchone()[0]
        active_human_owners = connection.execute(
            """SELECT COUNT(*)
               FROM workspace_memberships AS membership
               JOIN principals AS principal ON principal.id = membership.principal_id
               WHERE membership.workspace_id = ?
                 AND membership.role = 'owner'
                 AND membership.status = 'active'
                 AND principal.status = 'active'""",
            (OWNER_WORKSPACE_ID,),
        ).fetchone()[0]
    assert owner == ("owner", "active")
    assert owner_principal_status == "active"
    assert active_human_owners == 1
