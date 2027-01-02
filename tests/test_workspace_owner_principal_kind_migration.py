import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID, run_schema_migrations


def test_last_active_human_owner_cannot_become_service_principal(tmp_path):
    database = tmp_path / "last-human-owner-kind.sqlite3"
    create_app(str(database))

    with pytest.raises(
        sqlite3.IntegrityError, match="workspace must retain an active owner"
    ), sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE principals SET kind = 'service' WHERE id = ?",
            (OWNER_PRINCIPAL_ID,),
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT kind FROM principals WHERE id = ?", (OWNER_PRINCIPAL_ID,)
        ).fetchone()[0] == "human"
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger' "
            "AND name = 'principals_keep_human_workspace_owner_kind'"
        ).fetchone() is not None


def test_owner_kind_change_allowed_when_another_active_human_owner_remains(tmp_path):
    database = tmp_path / "alternate-human-owner-kind.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:alternate-owner', 'human', 'Alternate owner',
                       'active', '2027-01-02T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:alternate-owner', ?, 'principal:alternate-owner',
                   'owner', 'active', '2027-01-02T00:00:00+00:00'
               )""",
            (OWNER_WORKSPACE_ID,),
        )
        connection.execute(
            "UPDATE principals SET kind = 'service' WHERE id = ?",
            (OWNER_PRINCIPAL_ID,),
        )
        active_human_owners = connection.execute(
            """SELECT COUNT(*)
               FROM workspace_memberships AS membership
               JOIN principals AS principal ON principal.id = membership.principal_id
               WHERE membership.workspace_id = ?
                 AND membership.role = 'owner'
                 AND membership.status = 'active'
                 AND principal.status = 'active'
                 AND principal.kind = 'human'""",
            (OWNER_WORKSPACE_ID,),
        ).fetchone()[0]

    assert active_human_owners == 1


def test_applied_owner_kind_migration_rejects_missing_or_weakened_trigger(tmp_path):
    database = tmp_path / "damaged-owner-kind-trigger.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TRIGGER principals_keep_human_workspace_owner_kind")
        connection.execute(
            """CREATE TRIGGER principals_keep_human_workspace_owner_kind
               BEFORE UPDATE OF kind ON principals
               BEGIN SELECT 1; END"""
        )

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        with pytest.raises(
            RuntimeError, match="(?i)schema migration 9 postcondition failed"
        ):
            run_schema_migrations(connection)


def test_applied_owner_kind_migration_rejects_trigger_without_alternate_owner_guard(
    tmp_path,
):
    database = tmp_path / "weakened-owner-kind-trigger.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        row = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger' "
            "AND name = 'principals_keep_human_workspace_owner_kind'"
        ).fetchone()
        assert row is not None
        weakened_sql = row[0].replace("AND NOT EXISTS (", "AND EXISTS (", 1)
        assert weakened_sql != row[0]
        connection.execute(
            "DROP TRIGGER principals_keep_human_workspace_owner_kind"
        )
        connection.execute(weakened_sql)

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        with pytest.raises(
            RuntimeError, match="(?i)schema migration 9 postcondition failed"
        ):
            run_schema_migrations(connection)


def test_owner_kind_change_is_blocked_if_any_owned_workspace_loses_its_last_human_owner(
    tmp_path,
):
    database = tmp_path / "owner-kind-multiple-workspaces.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:alternate-owner', 'human', 'Alternate owner',
                       'active', '2027-01-02T00:00:00+00:00')"""
        )
        # The alternate owner protects only the original personal workspace.
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:alternate-owner', ?, 'principal:alternate-owner',
                   'owner', 'active', '2027-01-02T00:00:00+00:00'
               )""",
            (OWNER_WORKSPACE_ID,),
        )
        # The same principal is also the sole owner of a second workspace.
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:second-owner', 'second-owner', 'Second workspace',
                   'shared', 'private', ?, '2027-01-02T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:second-owner', 'workspace:second-owner', ?,
                   'owner', 'active', '2027-01-02T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )

    with pytest.raises(
        sqlite3.IntegrityError, match="workspace must retain an active owner"
    ), sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE principals SET kind = 'service' WHERE id = ?",
            (OWNER_PRINCIPAL_ID,),
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT kind FROM principals WHERE id = ?", (OWNER_PRINCIPAL_ID,)
        ).fetchone()[0] == "human"



def test_applied_owner_kind_migration_rejects_unrelated_principal_join(tmp_path):
    database = tmp_path / "unrelated-owner-kind-principal-join.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        row = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger' "
            "AND name = 'principals_keep_human_workspace_owner_kind'"
        ).fetchone()
        assert row is not None
        weakened_sql = row[0].replace(
            "principal.id = membership.principal_id", "1 = 1", 1
        )
        assert weakened_sql != row[0]
        connection.execute(
            "DROP TRIGGER principals_keep_human_workspace_owner_kind"
        )
        connection.execute(weakened_sql)

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        with pytest.raises(
            RuntimeError, match="(?i)schema migration 9 postcondition failed"
        ):
            run_schema_migrations(connection)
