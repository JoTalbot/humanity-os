import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.workspaces import WorkspaceAuthorizer


def _add_workspace_and_reviewer(database):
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
    return workspace_id


def test_reviewer_capability_grants_cannot_cross_workspace_boundaries(tmp_path):
    database = tmp_path / "capability-cross-workspace.sqlite3"
    create_app(str(database))
    target_workspace = _add_workspace_and_reviewer(database)
    authorizer = WorkspaceAuthorizer(database)

    # The reviewer is not a member of the owner's other (default) workspace.
    with pytest.raises(sqlite3.IntegrityError, match="active owner or admin"):
        authorizer.grant_reviewer_capability(
            OWNER_WORKSPACE_ID,
            "principal:isolated-reviewer",
            "memory:approve",
            OWNER_PRINCIPAL_ID,
        )

    grant_id = authorizer.grant_reviewer_capability(
        target_workspace,
        "principal:isolated-reviewer",
        "memory:approve",
        OWNER_PRINCIPAL_ID,
    )
    # A grant identifier alone must not let an administrator in another
    # workspace revoke the grant. The database trigger validates the grant's
    # own workspace, not merely the caller's global identity.
    with pytest.raises(sqlite3.IntegrityError, match="active owner or admin"):
        authorizer.revoke_capability(grant_id, OWNER_PRINCIPAL_ID)

    assert authorizer.require_capability(
        "principal:isolated-reviewer", target_workspace, "memory:approve"
    ).role == "reviewer"
