import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_WORKSPACE_ID


def test_resource_authorship_requires_active_human_workspace_membership(tmp_path):
    database = tmp_path / "resource-author-scope.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.executemany(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', ?, ?, '2026-12-23T00:00:00+00:00')""",
            [
                ("principal:suspended-author", "Suspended author", "suspended"),
                ("principal:orphan-author", "Orphan author", "active"),
                ("principal:active-author", "Active author", "active"),
            ],
        )
        connection.executemany(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', ?, '2026-12-23T00:00:00+00:00')""",
            [
                (
                    "membership:suspended-author",
                    OWNER_WORKSPACE_ID,
                    "principal:suspended-author",
                    "suspended",
                ),
                (
                    "membership:active-author",
                    OWNER_WORKSPACE_ID,
                    "principal:active-author",
                    "active",
                ),
            ],
        )

        for resource_id, actor_id in (
            ("suspended-resource", "principal:suspended-author"),
            ("orphan-resource", "principal:orphan-author"),
        ):
            with pytest.raises(
                sqlite3.IntegrityError,
                match="resource author must be active in workspace",
            ):
                connection.execute(
                    """INSERT INTO resource_authorship(
                           resource_type, resource_id, workspace_id, actor_kind,
                           actor_id, visibility, created_at
                       ) VALUES ('test', ?, ?, 'human', ?, 'workspace',
                                 '2026-12-23T00:00:00+00:00')""",
                    (resource_id, OWNER_WORKSPACE_ID, actor_id),
                )

        connection.execute(
            """INSERT INTO resource_authorship(
                   resource_type, resource_id, workspace_id, actor_kind,
                   actor_id, visibility, created_at
               ) VALUES (
                   'test', 'active-resource', ?, 'human', 'principal:active-author',
                   'workspace', '2026-12-23T00:00:00+00:00'
               )""",
            (OWNER_WORKSPACE_ID,),
        )
        assert connection.execute(
            "SELECT actor_id FROM resource_authorship WHERE resource_id = 'active-resource'"
        ).fetchone() == ("principal:active-author",)
