import sqlite3

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.workspaces import (
    WorkspaceAccessDenied,
    WorkspaceAuthorizer,
    WorkspaceSelectionRequired,
)


def _add_member(database, principal_id, role):
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', ?, 'active', '2026-12-06T00:00:00+00:00')""",
            (principal_id, principal_id),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, ?, 'active', '2026-12-06T00:00:00+00:00')""",
            (f"membership:{principal_id}", OWNER_WORKSPACE_ID, principal_id, role),
        )


def test_workspace_resolution_requires_active_membership_and_explicit_selection(tmp_path):
    database = tmp_path / "workspace-resolution.sqlite3"
    create_app(str(database))
    authorizer = WorkspaceAuthorizer(database)

    owner = authorizer.resolve_workspace(OWNER_PRINCIPAL_ID)
    assert owner.workspace_id == OWNER_WORKSPACE_ID
    assert owner.role == "owner"
    assert owner.privacy_mode == "private"

    with pytest.raises(WorkspaceAccessDenied, match="missing or inactive"):
        authorizer.resolve_workspace("principal:missing")

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:orphan', 'human', 'Orphan', 'active',
                       '2026-12-06T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:second', 'second', 'Second', 'personal',
                   'private', ?, '2026-12-06T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:owner:second', 'workspace:second', ?,
                   'owner', 'active', '2026-12-06T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )

    with pytest.raises(WorkspaceAccessDenied, match="no active workspace membership"):
        authorizer.resolve_workspace("principal:orphan")

    with pytest.raises(WorkspaceSelectionRequired, match="Select a workspace"):
        authorizer.resolve_workspace(OWNER_PRINCIPAL_ID)
    selected = authorizer.resolve_workspace(OWNER_PRINCIPAL_ID, "workspace:second")
    assert selected.workspace_id == "workspace:second"


def test_reviewer_capability_requires_explicit_owner_grant_and_can_be_revoked(tmp_path):
    database = tmp_path / "reviewer-grants.sqlite3"
    create_app(str(database))
    _add_member(database, "principal:reviewer", "reviewer")
    _add_member(database, "principal:editor", "editor")
    authorizer = WorkspaceAuthorizer(database)

    reviewer = authorizer.resolve_workspace("principal:reviewer")
    assert reviewer.role == "reviewer"
    with pytest.raises(WorkspaceAccessDenied, match="does not have capability"):
        authorizer.require_capability(
            "principal:reviewer", OWNER_WORKSPACE_ID, "memory:approve"
        )

    grant_id = authorizer.grant_reviewer_capability(
        OWNER_WORKSPACE_ID,
        "principal:reviewer",
        "memory:approve",
        OWNER_PRINCIPAL_ID,
    )
    assert authorizer.require_capability(
        "principal:reviewer", OWNER_WORKSPACE_ID, "memory:approve"
    ).role == "reviewer"

    with pytest.raises(sqlite3.IntegrityError, match="active owner or admin"):
        authorizer.grant_reviewer_capability(
            OWNER_WORKSPACE_ID,
            "principal:reviewer",
            "conflicts:resolve",
            "principal:editor",
        )

    with pytest.raises(sqlite3.IntegrityError, match="active owner or admin"):
        authorizer.revoke_capability(grant_id, "principal:editor")

    authorizer.revoke_capability(grant_id, OWNER_PRINCIPAL_ID)
    with pytest.raises(WorkspaceAccessDenied, match="does not have capability"):
        authorizer.require_capability(
            "principal:reviewer", OWNER_WORKSPACE_ID, "memory:approve"
        )

    replacement_grant = authorizer.grant_reviewer_capability(
        OWNER_WORKSPACE_ID,
        "principal:reviewer",
        "memory:approve",
        OWNER_PRINCIPAL_ID,
    )
    assert replacement_grant != grant_id
    authorizer.require_capability(
        "principal:reviewer", OWNER_WORKSPACE_ID, "memory:approve"
    )


def test_roles_have_only_their_declared_baseline_capabilities(tmp_path):
    database = tmp_path / "role-capabilities.sqlite3"
    create_app(str(database))
    _add_member(database, "principal:editor", "editor")
    _add_member(database, "principal:viewer", "viewer")
    authorizer = WorkspaceAuthorizer(database)

    assert authorizer.require_capability(
        "principal:editor", OWNER_WORKSPACE_ID, "resources:update"
    ).role == "editor"
    with pytest.raises(WorkspaceAccessDenied):
        authorizer.require_capability(
            "principal:editor", OWNER_WORKSPACE_ID, "memory:approve"
        )
    assert authorizer.require_capability(
        "principal:viewer", OWNER_WORKSPACE_ID, "resources:read"
    ).role == "viewer"
    with pytest.raises(WorkspaceAccessDenied):
        authorizer.require_capability(
            "principal:viewer", OWNER_WORKSPACE_ID, "resources:create"
        )
    assert authorizer.require_capability(
        OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID, "workspace:manage"
    ).role == "owner"



def test_http_middleware_rejects_nonmembers_and_requires_workspace_selection(tmp_path):
    database = tmp_path / "workspace-http-context.sqlite3"
    app = create_app(str(database))
    async def workspace_context(request: Request):
        return {
            "workspace_id": request.state.workspace_id,
            "role": request.state.workspace_role,
        }

    app.add_api_route(
        "/test/workspace-context", workspace_context, methods=["GET"]
    )
    client = TestClient(app, client=("127.0.0.1", 50000))

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:no-membership', 'human', 'No membership',
                       'active', '2026-12-06T00:00:00+00:00')"""
        )
    token, _ = app.state.auth_store.create_session("principal:no-membership")
    client.cookies.set("humanity_session", token)
    denied = client.get("/test/workspace-context")
    assert denied.status_code == 403

    token, _ = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", token)
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:second', 'second', 'Second', 'personal',
                   'private', ?, '2026-12-06T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:owner:second', 'workspace:second', ?,
                   'owner', 'active', '2026-12-06T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )

    selection_required = client.get("/test/workspace-context")
    assert selection_required.status_code == 400
    selected = client.get(
        "/test/workspace-context",
        headers={"X-Humanity-Workspace": "workspace:second"},
    )
    assert selected.status_code == 200
    assert selected.json() == {"workspace_id": "workspace:second", "role": "owner"}
