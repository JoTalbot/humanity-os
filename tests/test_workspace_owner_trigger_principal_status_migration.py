import sqlite3

import pytest

import humanity_os.schema as schema_module
from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


@pytest.mark.parametrize(
    ("statement", "parameter"),
    (
        (
            "DELETE FROM workspace_memberships WHERE id = ?",
            "membership:local-owner",
        ),
        (
            "UPDATE workspace_memberships SET role = 'admin' WHERE id = ?",
            "membership:local-owner",
        ),
        (
            "UPDATE workspace_memberships SET status = 'revoked' WHERE id = ?",
            "membership:local-owner",
        ),
        (
            "UPDATE principals SET status = 'suspended' WHERE id = ?",
            OWNER_PRINCIPAL_ID,
        ),
        (
            (
                "UPDATE workspace_memberships SET workspace_id = ? "
                "WHERE id = 'membership:local-owner'"
            ),
            "workspace:other",
        ),
    ),
)

def test_schema_upgrade_owner_triggers_preserve_active_human_owner(
    tmp_path, statement, parameter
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
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:other', 'other-workspace', 'Other workspace',
                   'shared', 'workspace', ?, '2026-12-31T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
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
        connection.executemany(
            "DELETE FROM schema_migrations WHERE version = ?",
            ((8,), (9,), (10,), (11,)),
        )

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert schema_module.run_schema_migrations(connection) == 11
        migration = connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 8"
        ).fetchone()
        assert migration["name"] == "active_human_owner_guard"

    with pytest.raises(
        sqlite3.IntegrityError, match="workspace must retain an active owner"
    ), sqlite3.connect(database) as connection:
        connection.execute(statement, (parameter,))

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


def test_active_human_owner_guard_migration_rolls_back_and_retries_atomically(
    tmp_path, monkeypatch
):
    database = tmp_path / "active-human-owner-guard-retry.sqlite3"
    create_app(str(database))

    # Recreate the exact pending-v8 state, including the previous v7 guards.
    with sqlite3.connect(database) as connection:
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
        connection.execute(
            """CREATE TRIGGER principals_keep_active_workspace_owner
               BEFORE UPDATE OF status ON principals
               WHEN OLD.kind = 'human' AND OLD.status = 'active'
                 AND NEW.status = 'suspended'
                 AND EXISTS (
                   SELECT 1 FROM workspace_memberships AS target
                   WHERE target.principal_id = OLD.id
                     AND target.role = 'owner' AND target.status = 'active'
                 )
               BEGIN SELECT RAISE(ABORT, 'workspace must retain an active owner'); END"""
        )
        connection.executemany(
            "DELETE FROM schema_migrations WHERE version = ?",
            ((8,), (9,), (10,), (11,)),
        )
        trigger_sql_before = {
            name: sql
            for name, sql in connection.execute(
                "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' ORDER BY name"
            )
        }
        domain_before = {
            table: tuple(connection.execute(f'SELECT * FROM "{table}"').fetchall())
            for (table,) in connection.execute(
                """SELECT name FROM sqlite_master
                   WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                     AND name != 'schema_migrations' ORDER BY name"""
            )
        }

    original_migrations = schema_module._MIGRATIONS
    original_migration = next(
        migration for version, _, migration in original_migrations if version == 8
    )

    def interrupted_migration(connection):
        original_migration(connection)
        raise RuntimeError("injected interruption after owner guard replacement")

    monkeypatch.setattr(
        schema_module,
        "_MIGRATIONS",
        tuple(
            (version, name, interrupted_migration if version == 8 else migration)
            for version, name, migration in original_migrations
        ),
    )

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        with pytest.raises(RuntimeError, match="injected interruption"):
            schema_module.run_schema_migrations(connection)

    # Rollback must restore all v7 triggers and leave the migration unrecorded.
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 8"
        ).fetchone() is None
        trigger_names = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger'"
            )
        }
        assert {
            "workspace_memberships_keep_owner_on_delete",
            "workspace_memberships_keep_owner_on_update",
            "principals_keep_active_workspace_owner",
        }.issubset(trigger_names)
        trigger_sql_after_failure = {
            name: sql
            for name, sql in connection.execute(
                "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' ORDER BY name"
            )
        }
        assert trigger_sql_after_failure == trigger_sql_before
        domain_after_failure = {
            table: tuple(connection.execute(f'SELECT * FROM "{table}"').fetchall())
            for (table,) in connection.execute(
                """SELECT name FROM sqlite_master
                   WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                     AND name != 'schema_migrations' ORDER BY name"""
            )
        }
        assert domain_after_failure == domain_before
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

    # A subsequent startup applies the same migration once and remains idempotent.
    monkeypatch.setattr(schema_module, "_MIGRATIONS", original_migrations)
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert schema_module.run_schema_migrations(connection) == 11
        assert schema_module.run_schema_migrations(connection) == 11
        applied = connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 8"
        ).fetchone()
        assert applied["name"] == "active_human_owner_guard"
        triggers = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger'"
            )
        }
        assert {
            "workspace_memberships_keep_owner_on_delete",
            "workspace_memberships_keep_owner_on_update",
            "principals_keep_active_workspace_owner",
        }.issubset(triggers)
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []



def test_active_human_owner_can_be_suspended_when_another_active_owner_remains(tmp_path):
    database = tmp_path / "owner-suspension-with-alternate-owner.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (
                   'principal:alternate-owner', 'human', 'Alternate owner',
                   'active', '2027-01-02T00:00:00+00:00'
               )"""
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
            "UPDATE principals SET status = 'suspended' WHERE id = ?",
            (OWNER_PRINCIPAL_ID,),
        )
        remaining = connection.execute(
            """SELECT membership.principal_id
               FROM workspace_memberships AS membership
               JOIN principals AS principal ON principal.id = membership.principal_id
               WHERE membership.workspace_id = ?
                 AND membership.role = 'owner'
                 AND membership.status = 'active'
                 AND principal.status = 'active'
                 AND principal.kind = 'human'""",
            (OWNER_WORKSPACE_ID,),
        ).fetchall()
        assert remaining == [("principal:alternate-owner",)]


def test_owner_revocation_guard_migration_rolls_back_and_retries_atomically(
    tmp_path, monkeypatch
):
    database = tmp_path / "owner-revocation-guard-retry.sqlite3"
    create_app(str(database))

    legacy_trigger = """CREATE TRIGGER principals_keep_active_workspace_owner
       BEFORE UPDATE OF status ON principals
       WHEN OLD.kind = 'human' AND OLD.status = 'active' AND NEW.status = 'suspended'
         AND EXISTS (
           SELECT 1
           FROM workspace_memberships AS target
           WHERE target.principal_id = OLD.id
             AND target.role = 'owner'
             AND target.status = 'active'
             AND NOT EXISTS (
               SELECT 1
               FROM workspace_memberships AS membership
               JOIN principals AS principal ON principal.id = membership.principal_id
               WHERE membership.workspace_id = target.workspace_id
                 AND membership.role = 'owner'
                 AND membership.status = 'active'
                 AND principal.status = 'active'
                 AND principal.kind = 'human'
                 AND membership.principal_id != OLD.id
             )
         )
       BEGIN SELECT RAISE(ABORT, 'workspace must retain an active owner'); END"""

    with sqlite3.connect(database) as connection:
        # Recreate the v8 trigger so migration 11 must replace it with the
        # stronger guard that also rejects revocation of the final human owner.
        connection.execute("DROP TRIGGER principals_keep_active_workspace_owner")
        connection.execute(legacy_trigger)
        connection.execute("DELETE FROM schema_migrations WHERE version = 11")
        trigger_sql_before = {
            name: sql
            for name, sql in connection.execute(
                "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' ORDER BY name"
            )
        }
        domain_before = {
            table: tuple(connection.execute(f'SELECT * FROM "{table}"').fetchall())
            for (table,) in connection.execute(
                """SELECT name FROM sqlite_master
                   WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                     AND name != 'schema_migrations' ORDER BY name"""
            )
        }

    original_migrations = schema_module._MIGRATIONS
    original_migration = next(
        migration for version, _, migration in original_migrations if version == 11
    )

    def interrupted_migration(connection):
        original_migration(connection)
        raise RuntimeError("injected interruption after owner revocation guard replacement")

    monkeypatch.setattr(
        schema_module,
        "_MIGRATIONS",
        tuple(
            (version, name, interrupted_migration if version == 11 else migration)
            for version, name, migration in original_migrations
        ),
    )

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        with pytest.raises(RuntimeError, match="injected interruption"):
            schema_module.run_schema_migrations(connection)

    # The failed DDL and migration marker must roll back together, preserving
    # the previously installed v8 guard and all workspace identity state.
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 11"
        ).fetchone() is None
        trigger_sql_after_failure = {
            name: sql
            for name, sql in connection.execute(
                "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' ORDER BY name"
            )
        }
        assert trigger_sql_after_failure == trigger_sql_before
        domain_after_failure = {
            table: tuple(connection.execute(f'SELECT * FROM "{table}"').fetchall())
            for (table,) in connection.execute(
                """SELECT name FROM sqlite_master
                   WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                     AND name != 'schema_migrations' ORDER BY name"""
            )
        }
        assert domain_after_failure == domain_before
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

    # A later startup must install the stronger guard exactly once and remain
    # idempotent; revocation of the final active human owner must then fail.
    monkeypatch.setattr(schema_module, "_MIGRATIONS", original_migrations)
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert schema_module.run_schema_migrations(connection) == 11
        assert schema_module.run_schema_migrations(connection) == 11
        applied = connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 11"
        ).fetchone()
        assert applied["name"] == "active_human_owner_revocation_guard"
        trigger_sql = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger' "
            "AND name = 'principals_keep_active_workspace_owner'"
        ).fetchone()["sql"].lower()
        assert "new.status != 'active'" in " ".join(trigger_sql.split())

    with pytest.raises(
        sqlite3.IntegrityError, match="workspace must retain an active owner"
    ), sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE principals SET status = 'suspended' WHERE id = ?",
            (OWNER_PRINCIPAL_ID,),
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT status FROM principals WHERE id = ?", (OWNER_PRINCIPAL_ID,)
        ).fetchone()[0] == "active"
        assert connection.execute(
            "SELECT role, status FROM workspace_memberships "
            "WHERE id = 'membership:local-owner'"
        ).fetchone() == ("owner", "active")
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize(
    "transition",
    ("principal_suspension", "membership_revocation"),
    ids=("principal-suspension", "membership-revocation"),
)
@pytest.mark.parametrize(
    "alternate_owner_in_second_workspace",
    (False, True),
    ids=("missing-alternate-in-one-workspace", "alternate-in-every-workspace"),
)
def test_owner_revocation_requires_alternate_human_owner_in_every_workspace(
    tmp_path, alternate_owner_in_second_workspace, transition
):
    database = tmp_path / "owner-revocation-multi-workspace.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (
                   'principal:alternate-owner', 'human', 'Alternate owner',
                   'active', '2027-01-02T00:00:00+00:00'
               )"""
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:second-owned', 'second-owned', 'Second owned workspace',
                   'shared', 'workspace', ?, '2027-01-02T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:target-owner-second', 'workspace:second-owned', ?,
                   'owner', 'active', '2027-01-02T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:alternate-owner-first', ?, 'principal:alternate-owner',
                   'owner', 'active', '2027-01-02T00:00:00+00:00'
               )""",
            (OWNER_WORKSPACE_ID,),
        )
        if alternate_owner_in_second_workspace:
            connection.execute(
                """INSERT INTO workspace_memberships(
                       id, workspace_id, principal_id, role, status, created_at
                   ) VALUES (
                       'membership:alternate-owner-second', 'workspace:second-owned',
                       'principal:alternate-owner', 'owner', 'active',
                       '2027-01-02T00:00:00+00:00'
                   )"""
            )

    if transition == "principal_suspension":
        statement = "UPDATE principals SET status = 'suspended' WHERE id = ?"
        parameters = (OWNER_PRINCIPAL_ID,)
    else:
        statement = (
            "UPDATE workspace_memberships SET status = 'revoked' "
            "WHERE principal_id = ? AND role = 'owner' AND status = 'active'"
        )
        parameters = (OWNER_PRINCIPAL_ID,)

    if alternate_owner_in_second_workspace:
        with sqlite3.connect(database) as connection:
            connection.execute(statement, parameters)
    else:
        with pytest.raises(
            sqlite3.IntegrityError, match="workspace must retain an active owner"
        ), sqlite3.connect(database) as connection:
            connection.execute(statement, parameters)

    with sqlite3.connect(database) as connection:
        principal_status = connection.execute(
            "SELECT status FROM principals WHERE id = ?", (OWNER_PRINCIPAL_ID,)
        ).fetchone()[0]
        assert principal_status == (
            "suspended"
            if transition == "principal_suspension" and alternate_owner_in_second_workspace
            else "active"
        )
        target_memberships = connection.execute(
            """SELECT workspace_id, status FROM workspace_memberships
               WHERE principal_id = ? AND role = 'owner' ORDER BY workspace_id""",
            (OWNER_PRINCIPAL_ID,),
        ).fetchall()
        expected_status = (
            "revoked"
            if transition == "membership_revocation" and alternate_owner_in_second_workspace
            else "active"
        )
        assert target_memberships == [
            (OWNER_WORKSPACE_ID, expected_status),
            ("workspace:second-owned", expected_status),
        ]
        second_workspace_owners = connection.execute(
            """SELECT principal.id
               FROM workspace_memberships AS membership
               JOIN principals AS principal ON principal.id = membership.principal_id
               WHERE membership.workspace_id = 'workspace:second-owned'
                 AND membership.role = 'owner'
                 AND membership.status = 'active'
                 AND principal.status = 'active'
                 AND principal.kind = 'human'
                 AND principal.id != ?""",
            (OWNER_PRINCIPAL_ID,),
        ).fetchall()
        assert bool(second_workspace_owners) is alternate_owner_in_second_workspace
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []



def test_applied_owner_revocation_migration_rejects_weakened_status_guard(tmp_path):
    database = tmp_path / "owner-revocation-weakened-trigger.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        trigger_sql = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger' "
            "AND name = 'principals_keep_active_workspace_owner'"
        ).fetchone()[0]
        weakened_sql = trigger_sql.replace(
            "NEW.status != 'active'", "NEW.status = 'suspended'"
        )
        assert weakened_sql != trigger_sql
        connection.execute("DROP TRIGGER principals_keep_active_workspace_owner")
        connection.execute(weakened_sql)

    # An applied migration marker is not proof that its durable trigger still
    # enforces the migration-11 invariant. Startup must fail closed.
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        with pytest.raises(
            RuntimeError,
            match="Schema migration 11 postcondition failed: invalid trigger",
        ):
            schema_module.run_schema_migrations(connection)

        applied = connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 11"
        ).fetchone()
        assert applied["name"] == "active_human_owner_revocation_guard"
        current_trigger_sql = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger' "
            "AND name = 'principals_keep_active_workspace_owner'"
        ).fetchone()[0]
        assert current_trigger_sql == weakened_sql
