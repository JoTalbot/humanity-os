import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.workspaces import WorkspaceAccessDenied, WorkspaceAuthorizer


def test_reviewer_capability_grants_cannot_cross_workspace_boundaries(tmp_path):
    database = tmp_path / "capability-cross-workspace.sqlite3"
    create_app(str(database))
    workspace_id = "workspace:capability-isolation"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'capability-isolation', 'Capability Isolation',
                         'shared', 'workspace', ?, '2026-12-15T00:00:00+00:00')""",
            (workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:owner:capability-isolation', ?, ?, 'owner',
                         'active', '2026-12-15T00:00:00+00:00')""",
            (workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:isolated-reviewer', 'human', 'Isolated Reviewer',
                       'active', '2026-12-15T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:isolated-reviewer', ?, 'principal:isolated-reviewer',
                         'reviewer', 'active', '2026-12-15T00:00:00+00:00')""",
            (workspace_id,),
        )
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:other-workspace-admin', 'human', 'Other Workspace Admin',
                       'active', '2026-12-15T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:other-workspace-admin', ?,
                         'principal:other-workspace-admin', 'admin', 'active',
                         '2026-12-15T00:00:00+00:00')""",
            (OWNER_WORKSPACE_ID,),
        )

    authorizer = WorkspaceAuthorizer(database)
    with pytest.raises(
        WorkspaceAccessDenied, match="active human reviewer membership"
    ):
        authorizer.grant_reviewer_capability(
            OWNER_WORKSPACE_ID,
            "principal:isolated-reviewer",
            "memory:approve",
            OWNER_PRINCIPAL_ID,
        )

    grant_id = authorizer.grant_reviewer_capability(
        workspace_id,
        "principal:isolated-reviewer",
        "memory:approve",
        OWNER_PRINCIPAL_ID,
    )
    with pytest.raises(sqlite3.IntegrityError, match="active owner or admin"):
        authorizer.revoke_capability(grant_id, "principal:other-workspace-admin")

    assert authorizer.require_capability(
        "principal:isolated-reviewer", workspace_id, "memory:approve"
    ).role == "reviewer"
