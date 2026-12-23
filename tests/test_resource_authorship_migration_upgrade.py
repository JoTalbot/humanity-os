import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.auth import AuthStore
from humanity_os.schema import OWNER_WORKSPACE_ID


def test_forward_migration_reinstalls_active_resource_author_guards(tmp_path):
    database = tmp_path / "resource-authorship-upgrade.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        # Simulate a database that already recorded migration 005 with the
        # earlier existence-only triggers, then upgraded through migration 006.
        connection.execute("DELETE FROM schema_migrations WHERE version = 7")
        connection.execute("DROP TRIGGER resource_authorship_actor_valid_insert")
        connection.execute("DROP TRIGGER resource_authorship_actor_valid_update")
        connection.execute(
            """CREATE TRIGGER resource_authorship_actor_valid_insert
               BEFORE INSERT ON resource_authorship
               WHEN (NEW.actor_kind = 'human' AND NOT EXISTS (
                        SELECT 1 FROM principals WHERE id = NEW.actor_id
                    ))
                 OR (NEW.actor_kind = 'service' AND NOT EXISTS (
                        SELECT 1 FROM service_identities WHERE id = NEW.actor_id
                    ))
               BEGIN SELECT RAISE(ABORT, 'resource author identity does not exist'); END"""
        )
        connection.execute(
            """CREATE TRIGGER resource_authorship_actor_valid_update
               BEFORE UPDATE OF actor_kind, actor_id ON resource_authorship
               WHEN (NEW.actor_kind = 'human' AND NOT EXISTS (
                        SELECT 1 FROM principals WHERE id = NEW.actor_id
                    ))
                 OR (NEW.actor_kind = 'service' AND NOT EXISTS (
                        SELECT 1 FROM service_identities WHERE id = NEW.actor_id
                    ))
               BEGIN SELECT RAISE(ABORT, 'resource author identity does not exist'); END"""
        )
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:legacy-author', 'human', 'Legacy author', 'active',
                       '2026-12-23T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:legacy-author', ?, 'principal:legacy-author',
                   'editor', 'active', '2026-12-23T00:00:00+00:00'
               )""",
            (OWNER_WORKSPACE_ID,),
        )
        connection.execute(
            """INSERT INTO resource_authorship(
                   resource_type, resource_id, workspace_id, actor_kind, actor_id,
                   visibility, created_at
               ) VALUES (
                   'test', 'legacy-authored-resource', ?, 'human',
                   'principal:legacy-author', 'workspace', '2026-12-23T00:00:00+00:00'
               )""",
            (OWNER_WORKSPACE_ID,),
        )
        connection.execute(
            "UPDATE principals SET status = 'suspended' WHERE id = 'principal:legacy-author'"
        )

    # AuthStore runs pending schema migrations on existing databases too.
    AuthStore(database)

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT MAX(version) FROM schema_migrations"
        ).fetchone()[0] == 7
        with pytest.raises(sqlite3.IntegrityError, match="resource author identity"):
            connection.execute(
                """INSERT INTO resource_authorship(
                       resource_type, resource_id, workspace_id, actor_kind, actor_id,
                       visibility, created_at
                   ) VALUES (
                       'test', 'new-suspended-resource', ?, 'human',
                       'principal:legacy-author', 'workspace', '2026-12-23T00:00:00+00:00'
                   )""",
                (OWNER_WORKSPACE_ID,),
            )
        update_guard = connection.execute(
            """SELECT sql FROM sqlite_master
               WHERE type = 'trigger'
                 AND name = 'resource_authorship_actor_valid_update'"""
        ).fetchone()[0]
        assert "status = 'active'" in update_guard
        assert "workspace_memberships" in update_guard

        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:orphan-author', 'human', 'Orphan author', 'active',
                       '2026-12-23T00:00:00+00:00')"""
        )
        with pytest.raises(sqlite3.IntegrityError, match="resource author identity"):
            connection.execute(
                """INSERT INTO resource_authorship(
                       resource_type, resource_id, workspace_id, actor_kind, actor_id,
                       visibility, created_at
                   ) VALUES (
                       'test', 'orphan-authored-resource', ?, 'human',
                       'principal:orphan-author', 'workspace', '2026-12-23T00:00:00+00:00'
                   )""",
                (OWNER_WORKSPACE_ID,),
            )
