import sqlite3

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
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


def test_existing_session_rechecks_membership_after_revocation_and_workspace_switch(
    tmp_path,
):
    database = tmp_path / "session-membership-revocation.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:membership-switch"
    before_workspace = "workspace:membership-before"
    after_workspace = "workspace:membership-after"
    now = "2026-12-18T00:00:00+00:00"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT OR IGNORE INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Owner principal', 'active', ?)""",
            (OWNER_PRINCIPAL_ID, now),
        )
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Membership switch principal', 'active', ?)""",
            (principal_id, now),
        )
        for workspace_id, slug in (
            (before_workspace, "membership-before"),
            (after_workspace, "membership-after"),
        ):
            connection.execute(
                """INSERT INTO workspaces(
                       id, slug, name, kind, privacy_mode,
                       created_by_principal_id, created_at
                   ) VALUES (?, ?, ?, 'shared', 'workspace', ?, ?)""",
                (workspace_id, slug, slug, OWNER_PRINCIPAL_ID, now),
            )
            connection.execute(
                """INSERT INTO workspace_memberships(
                       id, workspace_id, principal_id, role, status, created_at
                   ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
                (f'owner:{slug}', workspace_id, OWNER_PRINCIPAL_ID, now),
            )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', ?)""",
            ("membership:before", before_workspace, principal_id, now),
        )

    token, _ = app.state.auth_store.create_session(principal_id)

    async def workspace_context(request: Request):
        return {"workspace_id": request.state.workspace_id}

    app.add_api_route("/test/workspace-context", workspace_context, methods=["GET"])
    client = TestClient(app, client=("127.0.0.1", 12345))
    client.cookies.set("humanity_session", token)

    initial = client.get(
        "/test/workspace-context",
        headers={"X-Humanity-Workspace": before_workspace},
    )
    assert initial.status_code == 200
    assert initial.json() == {"workspace_id": before_workspace}

    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE workspace_memberships SET status = 'revoked'
               WHERE id = 'membership:before'"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:after', ?, ?, 'viewer', 'active', ?)""",
            (after_workspace, principal_id, now),
        )

    revoked_workspace = client.get(
        "/test/workspace-context",
        headers={"X-Humanity-Workspace": before_workspace},
    )
    assert revoked_workspace.status_code == 403
    assert "No active membership" in revoked_workspace.json()["detail"]

    switched_workspace = client.get(
        "/test/workspace-context",
        headers={"X-Humanity-Workspace": after_workspace},
    )
    assert switched_workspace.status_code == 200
    assert switched_workspace.json() == {"workspace_id": after_workspace}
    assert app.state.auth_store.resolve_session_principal(token) == principal_id
