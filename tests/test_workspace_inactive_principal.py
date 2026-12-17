import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_WORKSPACE_ID
from humanity_os.workspaces import WorkspaceAccessDenied, WorkspaceAuthorizer


def test_inactive_principal_cannot_resolve_active_workspace_membership(tmp_path):
    database = tmp_path / "inactive-principal.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:inactive', 'human', 'Inactive principal',
                       'suspended', '2026-12-17T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:inactive', ?, 'principal:inactive', 'admin',
                   'active', '2026-12-17T00:00:00+00:00'
               )""",
            (OWNER_WORKSPACE_ID,),
        )

    authorizer = WorkspaceAuthorizer(database)

    with pytest.raises(WorkspaceAccessDenied, match="missing or inactive"):
        authorizer.resolve_workspace("principal:inactive", OWNER_WORKSPACE_ID)

    with pytest.raises(WorkspaceAccessDenied, match="missing or inactive"):
        authorizer.require_capability(
            "principal:inactive", OWNER_WORKSPACE_ID, "workspace:read"
        )
