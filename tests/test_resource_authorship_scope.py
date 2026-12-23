import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_resource_authorship_requires_active_membership_in_exact_workspace(tmp_path):
    database = tmp_path / "resource-authorship-scope.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.executemany(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', ?, 'active', '2026-12-23T00:00:00+00:00')""",
            [
                ("principal:orphan-author", "Orphan author"),
                ("principal:member-author", "Workspace member"),
            ],
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:member-author', ?, 'principal:member-author',
                   'editor', 'active', '2026-12-23T00:00:00+00:00'
               )""",
            (OWNER_WORKSPACE_ID,),
        )

        with pytest.raises(sqlite3.IntegrityError, match="resource author identity"):
            connection.execute(
                """INSERT INTO resource_authorship(
                       resource_type, resource_id, workspace_id, actor_kind, actor_id,
                       visibility, created_at
                   ) VALUES (
                       'test', 'orphan-resource', ?, 'human', 'principal:orphan-author',
                       'workspace', '2026-12-23T00:00:00+00:00'
                   )""",
                (OWNER_WORKSPACE_ID,),
            )

        connection.execute(
            """INSERT INTO resource_authorship(
                   resource_type, resource_id, workspace_id, actor_kind, actor_id,
                   visibility, created_at
               ) VALUES (
                   'test', 'member-resource', ?, 'human', 'principal:member-author',
                   'workspace', '2026-12-23T00:00:00+00:00'
               )""",
            (OWNER_WORKSPACE_ID,),
        )
        assert connection.execute(
            "SELECT actor_id FROM resource_authorship WHERE resource_id = 'member-resource'"
        ).fetchone() == ("principal:member-author",)

        # Changing the author to an identity without membership is rejected.
        with pytest.raises(sqlite3.IntegrityError, match="resource author identity"):
            connection.execute(
                """UPDATE resource_authorship
                   SET actor_id = 'principal:orphan-author'
                   WHERE resource_id = 'member-resource'"""
            )

        # Membership in a different workspace is not sufficient.
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:other', 'other', 'Other workspace', 'shared',
                   'workspace', ?, '2026-12-23T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        with pytest.raises(sqlite3.IntegrityError, match="resource author identity"):
            connection.execute(
                """INSERT INTO resource_authorship(
                       resource_type, resource_id, workspace_id, actor_kind, actor_id,
                       visibility, created_at
                   ) VALUES (
                       'test', 'cross-workspace-resource', 'workspace:other', 'human',
                       'principal:member-author', 'workspace', '2026-12-23T00:00:00+00:00'
                   )"""
            )

        # Existing authorship rows cannot be moved to another workspace either.
        with pytest.raises(sqlite3.IntegrityError, match="resource authorship identity is immutable"):
            connection.execute(
                """UPDATE resource_authorship
                   SET workspace_id = 'workspace:other'
                   WHERE resource_id = 'member-resource'"""
            )
