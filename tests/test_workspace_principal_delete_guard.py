import re
import sqlite3

import pytest

import humanity_os.schema as schema_module
from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_deleting_last_active_human_owner_principal_is_rejected(tmp_path):
    """Principal deletion must not cascade away the final human owner."""
    database = tmp_path / "delete-last-human-owner-principal.sqlite3"
    create_app(str(database))
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (
                   'principal:delete-target', 'human', 'Delete target',
                   'active', '2027-01-02T00:00:00+00:00'
               )"""
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:delete-target', 'delete-target', 'Delete target',
                   'shared', 'private', ?, '2027-01-02T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:delete-target', 'workspace:delete-target',
                   'principal:delete-target', 'owner', 'active',
                   '2027-01-02T00:00:00+00:00'
               )"""
        )

    with (
        pytest.raises(
            sqlite3.IntegrityError,
            match="workspace must retain an active owner",
        ),
        sqlite3.connect(database) as connection,
    ):
        connection.execute(
            "DELETE FROM principals WHERE id = 'principal:delete-target'"
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM principals WHERE id = 'principal:delete-target'"
        ).fetchone() == (1,)
        assert connection.execute(
            """SELECT 1 FROM workspace_memberships
               WHERE id = 'membership:delete-target'
                 AND role = 'owner' AND status = 'active'"""
        ).fetchone() == (1,)

def test_deleting_human_owner_principal_is_allowed_with_replacement_owner(tmp_path):
    """Deleting an owner principal is safe when another active human owner remains."""
    database = tmp_path / "delete-replaced-human-owner-principal.sqlite3"
    create_app(str(database))
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES
                   ('principal:delete-target', 'human', 'Delete target',
                    'active', '2027-01-02T00:00:00+00:00'),
                   ('principal:replacement-owner', 'human', 'Replacement owner',
                    'active', '2027-01-02T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:delete-replaced', 'delete-replaced', 'Delete replaced',
                   'shared', 'private', ?, '2027-01-02T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.executemany(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, 'workspace:delete-replaced', ?, 'owner', 'active',
                         '2027-01-02T00:00:00+00:00')""",
            (
                ("membership:delete-target", "principal:delete-target"),
                ("membership:replacement-owner", "principal:replacement-owner"),
            ),
        )
        connection.execute(
            "DELETE FROM principals WHERE id = 'principal:delete-target'"
        )
        remaining = connection.execute(
            """SELECT principal.id
               FROM workspace_memberships AS membership
               JOIN principals AS principal ON principal.id = membership.principal_id
               WHERE membership.workspace_id = 'workspace:delete-replaced'
                 AND membership.role = 'owner'
                 AND membership.status = 'active'
                 AND principal.kind = 'human'
                 AND principal.status = 'active'"""
        ).fetchall()

    assert remaining == [("principal:replacement-owner",)]

def test_deleting_owner_is_rejected_if_any_workspace_would_lose_its_last_human_owner(
    tmp_path,
):
    """The delete guard must check every workspace membership of a principal."""
    database = tmp_path / "delete-owner-across-workspaces.sqlite3"
    create_app(str(database))
    with sqlite3.connect(database) as connection:
        connection.executemany(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (?, 'human', ?, 'active', '2027-01-02T00:00:00+00:00')""",
            (
                ("principal:multi-workspace-delete", "Multi-workspace owner"),
                ("principal:first-workspace-replacement", "Replacement owner"),
            ),
        )
        connection.executemany(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (?, ?, ?, 'shared', 'private', ?, '2027-01-02T00:00:00+00:00')""",
            (
                (
                    "workspace:multi-delete-first",
                    "multi-delete-first",
                    "Multi delete first",
                    OWNER_PRINCIPAL_ID,
                ),
                (
                    "workspace:multi-delete-second",
                    "multi-delete-second",
                    "Multi delete second",
                    OWNER_PRINCIPAL_ID,
                ),
            ),
        )
        connection.executemany(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2027-01-02T00:00:00+00:00')""",
            (
                (
                    "membership:multi-delete-first-target",
                    "workspace:multi-delete-first",
                    "principal:multi-workspace-delete",
                ),
                (
                    "membership:multi-delete-first-replacement",
                    "workspace:multi-delete-first",
                    "principal:first-workspace-replacement",
                ),
                (
                    "membership:multi-delete-second-target",
                    "workspace:multi-delete-second",
                    "principal:multi-workspace-delete",
                ),
            ),
        )

    with (
        pytest.raises(
            sqlite3.IntegrityError,
            match="workspace must retain an active owner",
        ),
        sqlite3.connect(database) as connection,
    ):
        connection.execute(
            "DELETE FROM principals WHERE id = 'principal:multi-workspace-delete'"
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM principals WHERE id = 'principal:multi-workspace-delete'"
        ).fetchone() == (1,)
        memberships = connection.execute(
            """SELECT workspace_id, principal_id
               FROM workspace_memberships
               WHERE principal_id = 'principal:multi-workspace-delete'
               ORDER BY workspace_id"""
        ).fetchall()

    assert memberships == [
        ("workspace:multi-delete-first", "principal:multi-workspace-delete"),
        ("workspace:multi-delete-second", "principal:multi-workspace-delete"),
    ]

def test_deleting_last_human_owner_principal_is_rejected_when_service_owner_exists(
    tmp_path,
):
    """A service owner cannot replace the final active human owner on deletion."""
    database = tmp_path / "delete-human-owner-with-service-replacement.sqlite3"
    create_app(str(database))
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (
                   'principal:service-delete-replacement', 'service',
                   'Service replacement', 'active', '2027-01-02T00:00:00+00:00'
               )"""
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (
                   'workspace:service-delete-replacement',
                   'service-delete-replacement', 'Service delete replacement',
                   'shared', 'private', ?, '2027-01-02T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.executemany(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, 'workspace:service-delete-replacement', ?, 'owner',
                         'active', '2027-01-02T00:00:00+00:00')""",
            (
                (
                    "membership:human-delete-target",
                    OWNER_PRINCIPAL_ID,
                ),
                (
                    "membership:service-delete-replacement",
                    "principal:service-delete-replacement",
                ),
            ),
        )

    with (
        pytest.raises(
            sqlite3.IntegrityError,
            match="workspace must retain an active owner",
        ),
        sqlite3.connect(database) as connection,
    ):
        connection.execute(
            f"DELETE FROM principals WHERE id = '{OWNER_PRINCIPAL_ID}'"
        )

    with sqlite3.connect(database) as connection:
        human_owner = connection.execute(
            "SELECT 1 FROM principals WHERE id = ?", (OWNER_PRINCIPAL_ID,)
        ).fetchone()
        service_owner = connection.execute(
            """SELECT role, status FROM workspace_memberships
               WHERE id = 'membership:service-delete-replacement'"""
        ).fetchone()

    assert human_owner == (1,)
    assert service_owner == ("owner", "active")

def test_deleting_multi_workspace_owner_is_allowed_when_every_workspace_has_replacement(
    tmp_path,
):
    """Deletion is safe only when each owned workspace retains a human owner."""
    database = tmp_path / "delete-multi-workspace-owner-with-replacements.sqlite3"
    create_app(str(database))
    with sqlite3.connect(database) as connection:
        connection.executemany(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (?, 'human', ?, 'active', '2027-01-02T00:00:00+00:00')""",
            (
                ("principal:multi-delete-target", "Multi-workspace target"),
                ("principal:replacement-default", "Default replacement"),
                ("principal:replacement-second", "Second replacement"),
            ),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (
                   'workspace:multi-delete-safe', 'multi-delete-safe',
                   'Multi delete safe', 'shared', 'private', ?,
                   '2027-01-02T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.executemany(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2027-01-02T00:00:00+00:00')""",
            (
                (
                    "membership:multi-delete-default-target",
                    OWNER_WORKSPACE_ID,
                    "principal:multi-delete-target",
                ),
                (
                    "membership:multi-delete-default-replacement",
                    OWNER_WORKSPACE_ID,
                    "principal:replacement-default",
                ),
                (
                    "membership:multi-delete-second-target",
                    "workspace:multi-delete-safe",
                    "principal:multi-delete-target",
                ),
                (
                    "membership:multi-delete-second-replacement",
                    "workspace:multi-delete-safe",
                    "principal:replacement-second",
                ),
            ),
        )

        connection.execute(
            "DELETE FROM principals WHERE id = 'principal:multi-delete-target'"
        )

        assert connection.execute(
            "SELECT 1 FROM principals WHERE id = 'principal:multi-delete-target'"
        ).fetchone() is None
        remaining = connection.execute(
            """SELECT workspace_id, principal_id
               FROM workspace_memberships
               WHERE role = 'owner' AND status = 'active'
                 AND principal_id IN (
                     'principal:replacement-default',
                     'principal:replacement-second'
                 )
                 AND workspace_id IN (?, 'workspace:multi-delete-safe')
               ORDER BY workspace_id, principal_id""",
            (OWNER_WORKSPACE_ID,),
        ).fetchall()

    assert remaining == [
        (OWNER_WORKSPACE_ID, "principal:replacement-default"),
        ("workspace:multi-delete-safe", "principal:replacement-second"),
    ]

def test_principal_delete_guard_migration_rolls_back_and_retries_atomically(
    tmp_path, monkeypatch
):
    """Migration 12 must not persist its trigger or marker after a mid-DDL fault."""
    database = tmp_path / "principal-delete-guard-atomic-retry.sqlite3"
    create_app(str(database))
    trigger_name = "principals_keep_active_workspace_owner_on_delete"

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TRIGGER IF EXISTS " + trigger_name)
        connection.execute("DELETE FROM schema_migrations WHERE version = 12")
        domain_before = {
            table: tuple(
                tuple(row)
                for row in connection.execute(f'SELECT * FROM "{table}"').fetchall()
            )
            for table in ("principals", "workspaces", "workspace_memberships")
        }

    original_migrations = schema_module._MIGRATIONS
    original_migration = next(
        migration for version, _, migration in original_migrations if version == 12
    )

    def interrupted_migration(connection):
        original_migration(connection)
        raise RuntimeError("injected interruption after principal-delete trigger creation")

    monkeypatch.setattr(
        schema_module,
        "_MIGRATIONS",
        tuple(
            (
                version,
                name,
                interrupted_migration if version == 12 else migration,
            )
            for version, name, migration in original_migrations
        ),
    )

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        with pytest.raises(
            RuntimeError, match="injected interruption after principal-delete trigger"
        ):
            schema_module.run_schema_migrations(connection)

    # Reopening must show that both the DDL and migration marker rolled back.
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 12"
        ).fetchone() is None
        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'trigger' AND name = ?",
            (trigger_name,),
        ).fetchone() is None
        domain_after_failure = {
            table: tuple(
                tuple(row)
                for row in connection.execute(f'SELECT * FROM "{table}"').fetchall()
            )
            for table in ("principals", "workspaces", "workspace_memberships")
        }
        assert domain_after_failure == domain_before
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

    # A clean startup retries migration 12 exactly once and remains idempotent.
    monkeypatch.setattr(schema_module, "_MIGRATIONS", original_migrations)
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert schema_module.run_schema_migrations(connection) == 12
        assert schema_module.run_schema_migrations(connection) == 12
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 12"
        ).fetchone()[0] == "active_human_owner_delete_guard"
        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'trigger' AND name = ?",
            (trigger_name,),
        ).fetchone() is not None
        domain_after_retry = {
            table: tuple(
                tuple(row)
                for row in connection.execute(f'SELECT * FROM "{table}"').fetchall()
            )
            for table in ("principals", "workspaces", "workspace_memberships")
        }
        assert domain_after_retry == domain_before
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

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
            r"principal\.id\s*=\s*membership\.principal_id",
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
