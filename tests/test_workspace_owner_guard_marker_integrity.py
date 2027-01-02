"""Fail-closed validation for the applied last-active-owner guard migration."""

import re
import sqlite3

import pytest

import humanity_os.schema as schema_module
from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_applied_owner_guard_marker_accepts_intact_triggers(tmp_path):
    database = tmp_path / "intact-owner-guard.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert schema_module.run_schema_migrations(connection) == 12
        active_owners = connection.execute(
            """SELECT COUNT(*)
               FROM workspace_memberships
               WHERE workspace_id = ? AND principal_id = ?
                 AND role = 'owner' AND status = 'active'""",
            (OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID),
        ).fetchone()[0]
        assert active_owners == 1


_OWNER_GUARD_TRIGGERS = (
    (
        "workspace_memberships_keep_owner_on_delete",
        "BEFORE DELETE ON workspace_memberships",
    ),
    (
        "workspace_memberships_keep_owner_on_update",
        "BEFORE UPDATE OF role, status, workspace_id ON workspace_memberships",
    ),
    (
        "principals_keep_active_workspace_owner",
        "BEFORE UPDATE OF status ON principals",
    ),
)


@pytest.mark.parametrize(("trigger_name", "_trigger_event"), _OWNER_GUARD_TRIGGERS)
def test_applied_owner_guard_marker_rejects_missing_trigger(
    tmp_path, trigger_name, _trigger_event
):
    database = tmp_path / f"missing-{trigger_name}.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 8"
        ).fetchone()[0] == "active_human_owner_guard"
        if trigger_name == "principals_keep_active_workspace_owner":
            connection.execute("DELETE FROM schema_migrations WHERE version = 11")
        connection.execute(f'DROP TRIGGER "{trigger_name}"')

    with sqlite3.connect(database) as connection, pytest.raises(
        RuntimeError,
        match=f"Schema migration 8 postcondition failed: missing trigger {trigger_name}",
    ):
        connection.row_factory = sqlite3.Row
        schema_module.run_schema_migrations(connection)


@pytest.mark.parametrize(
    ("trigger_name", "trigger_event"),
    (
        (
            "workspace_memberships_keep_owner_on_delete",
            "BEFORE DELETE ON workspace_memberships",
        ),
        (
            "workspace_memberships_keep_owner_on_update",
            "BEFORE UPDATE OF role, status, workspace_id ON workspace_memberships",
        ),
        (
            "principals_keep_active_workspace_owner",
            "BEFORE UPDATE OF status ON principals",
        ),
    ),
)
def test_applied_owner_guard_marker_rejects_weakened_trigger(
    tmp_path, trigger_name, trigger_event
):
    database = tmp_path / f"weakened-{trigger_name}.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 8"
        ).fetchone()[0] == "active_human_owner_guard"
        if trigger_name == "principals_keep_active_workspace_owner":
            # Exercise migration 8's historical predicate independently of the
            # stronger migration-11 marker, which validates the same trigger.
            connection.execute("DELETE FROM schema_migrations WHERE version = 11")
        connection.execute(f'DROP TRIGGER "{trigger_name}"')
        connection.execute(
            f"""CREATE TRIGGER "{trigger_name}"
                {trigger_event}
                BEGIN SELECT 1; END"""
        )

    with sqlite3.connect(database) as connection, pytest.raises(
        RuntimeError,
        match=f"Schema migration 8 postcondition failed: invalid trigger {trigger_name}",
    ):
        connection.row_factory = sqlite3.Row
        schema_module.run_schema_migrations(connection)

_NEW_OWNER_GUARD_TRIGGERS = (
    (
        9,
        "active_human_owner_kind_guard",
        "principals_keep_active_human_owner_kind",
        "BEFORE UPDATE OF kind ON principals",
    ),
    (
        10,
        "active_human_owner_membership_identity_guard",
        "workspace_memberships_keep_human_owner_identity",
        "BEFORE UPDATE OF principal_id ON workspace_memberships",
    ),
    (
        11,
        "active_human_owner_revocation_guard",
        "principals_keep_active_workspace_owner",
        "BEFORE UPDATE OF status ON principals",
    ),
)


@pytest.mark.parametrize(
    ("version", "migration_name", "trigger_name", "_trigger_event"),
    _NEW_OWNER_GUARD_TRIGGERS,
)
def test_applied_new_owner_guard_markers_reject_missing_triggers(
    tmp_path, version, migration_name, trigger_name, _trigger_event
):
    database = tmp_path / f"missing-migration-{version}-{trigger_name}.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = ?", (version,)
        ).fetchone()[0] == migration_name
        connection.execute(f'DROP TRIGGER "{trigger_name}"')

    with sqlite3.connect(database) as connection, pytest.raises(
        RuntimeError,
        match=f"Schema migration {version} postcondition failed: missing trigger {trigger_name}",
    ):
        connection.row_factory = sqlite3.Row
        schema_module.run_schema_migrations(connection)


@pytest.mark.parametrize(
    ("version", "migration_name", "trigger_name", "trigger_event"),
    _NEW_OWNER_GUARD_TRIGGERS,
)
def test_applied_new_owner_guard_markers_reject_weakened_triggers(
    tmp_path, version, migration_name, trigger_name, trigger_event
):
    database = tmp_path / f"weakened-migration-{version}-{trigger_name}.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = ?", (version,)
        ).fetchone()[0] == migration_name
        connection.execute(f'DROP TRIGGER "{trigger_name}"')
        connection.execute(
            f"""CREATE TRIGGER "{trigger_name}"
                {trigger_event}
                BEGIN SELECT 1; END"""
        )

    with sqlite3.connect(database) as connection, pytest.raises(
        RuntimeError,
        match=f"Schema migration {version} postcondition failed: invalid trigger {trigger_name}",
    ):
        connection.row_factory = sqlite3.Row
        schema_module.run_schema_migrations(connection)


@pytest.mark.parametrize(
    ("version", "trigger_name", "weakened_predicate"),
    (
        (
            9,
            "principals_keep_active_human_owner_kind",
            "membership.principal_id != old.id",
        ),
        (
            10,
            "workspace_memberships_keep_human_owner_identity",
            "membership.id != old.id",
        ),
    ),
)
def test_applied_new_owner_guard_markers_reject_missing_self_exclusion(
    tmp_path, version, trigger_name, weakened_predicate
):
    database = tmp_path / f"weakened-self-exclusion-{version}.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        trigger_sql = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name = ?",
            (trigger_name,),
        ).fetchone()[0]
        assert weakened_predicate in trigger_sql.lower()
        connection.execute(f'DROP TRIGGER "{trigger_name}"')
        weakened_sql, replacements = re.subn(
            re.escape(weakened_predicate),
            "1 = 1",
            trigger_sql,
            count=1,
            flags=re.IGNORECASE,
        )
        assert replacements == 1
        connection.execute(weakened_sql)

    with sqlite3.connect(database) as connection, pytest.raises(
        RuntimeError,
        match=f"Schema migration {version} postcondition failed: invalid trigger {trigger_name}",
    ):
        connection.row_factory = sqlite3.Row
        schema_module.run_schema_migrations(connection)



def test_applied_revocation_guard_marker_rejects_suspended_only_trigger(tmp_path):
    database = tmp_path / "weakened-owner-revocation-guard.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        trigger_sql = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger' "
            "AND name = 'principals_keep_active_workspace_owner'"
        ).fetchone()[0]
        weakened_sql, replacements = re.subn(
            r"new\.status\s*!=\s*'active'",
            "new.status = 'suspended'",
            trigger_sql,
            count=1,
            flags=re.IGNORECASE,
        )
        assert replacements == 1
        connection.execute("DROP TRIGGER principals_keep_active_workspace_owner")
        connection.execute(weakened_sql)

    with sqlite3.connect(database) as connection, pytest.raises(
        RuntimeError,
        match="Schema migration 11 postcondition failed: invalid trigger "
              "principals_keep_active_workspace_owner",
    ):
        connection.row_factory = sqlite3.Row
        schema_module.run_schema_migrations(connection)

def test_applied_principal_delete_guard_marker_rejects_missing_trigger(tmp_path):
    database = tmp_path / "missing-principal-delete-guard.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 12"
        ).fetchone()[0] == "active_human_owner_delete_guard"
        connection.execute(
            "DROP TRIGGER principals_keep_active_workspace_owner_on_delete"
        )

    with sqlite3.connect(database) as connection, pytest.raises(
        RuntimeError,
        match=(
            "Schema migration 12 postcondition failed: missing trigger "
            "principals_keep_active_workspace_owner_on_delete"
        ),
    ):
        connection.row_factory = sqlite3.Row
        schema_module.run_schema_migrations(connection)


def test_applied_principal_delete_guard_marker_rejects_unrelated_principal_join(tmp_path):
    database = tmp_path / "unrelated-principal-delete-guard.sqlite3"
    create_app(str(database))

    trigger_name = "principals_keep_active_workspace_owner_on_delete"
    with sqlite3.connect(database) as connection:
        trigger_sql = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name = ?",
            (trigger_name,),
        ).fetchone()[0]
        weakened_sql, replacements = re.subn(
            r"principal\\.id\\s*=\\s*membership\\.principal_id",
            "1 = 1",
            trigger_sql,
            count=1,
            flags=re.IGNORECASE,
        )
        assert replacements == 1
        connection.execute(f'DROP TRIGGER "{trigger_name}"')
        connection.execute(weakened_sql)

    with sqlite3.connect(database) as connection, pytest.raises(
        RuntimeError,
        match=(
            "Schema migration 12 postcondition failed: invalid trigger "
            "principals_keep_active_workspace_owner_on_delete"
        ),
    ):
        connection.row_factory = sqlite3.Row
        schema_module.run_schema_migrations(connection)


def test_applied_principal_delete_guard_marker_rejects_weakened_trigger(tmp_path):
    database = tmp_path / "weakened-principal-delete-guard.sqlite3"
    create_app(str(database))

    trigger_name = "principals_keep_active_workspace_owner_on_delete"
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 12"
        ).fetchone()[0] == "active_human_owner_delete_guard"
        trigger_sql = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name = ?",
            (trigger_name,),
        ).fetchone()[0]
        weakened_sql, replacements = re.subn(
            r"membership\.principal_id\s*!=\s*old\.id",
            "1 = 1",
            trigger_sql,
            count=1,
            flags=re.IGNORECASE,
        )
        assert replacements == 1
        connection.execute(f'DROP TRIGGER "{trigger_name}"')
        connection.execute(weakened_sql)

    with sqlite3.connect(database) as connection, pytest.raises(
        RuntimeError,
        match=(
            "Schema migration 12 postcondition failed: invalid trigger "
            "principals_keep_active_workspace_owner_on_delete"
        ),
    ):
        connection.row_factory = sqlite3.Row
        schema_module.run_schema_migrations(connection)

