import sqlite3

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_WORKSPACE_ID


@pytest.mark.parametrize("membership_status", ["suspended", "revoked"])
def test_existing_session_loses_workspace_access_after_membership_status_change(
    tmp_path, membership_status
):
    database = tmp_path / f"membership-{membership_status}.sqlite3"
    app = create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (
                   'principal:collaborator', 'human', 'Collaborator', 'active',
                   '2026-12-06T00:00:00+00:00'
               )"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:collaborator', ?, 'principal:collaborator',
                   'viewer', 'active', '2026-12-06T00:00:00+00:00'
               )""",
            (OWNER_WORKSPACE_ID,),
        )

    async def workspace_context(request: Request):
        return {
            "principal_id": request.state.principal_id,
            "workspace_id": request.state.workspace_id,
            "workspace_role": request.state.workspace_role,
        }

    app.add_api_route(
        "/test/membership-context", workspace_context, methods=["GET"]
    )
    client = TestClient(app, client=("127.0.0.1", 50000))
    token, _ = app.state.auth_store.create_session("principal:collaborator")
    client.cookies.set("humanity_session", token)

    allowed = client.get("/test/membership-context")
    assert allowed.status_code == 200
    assert allowed.json() == {
        "principal_id": "principal:collaborator",
        "workspace_id": OWNER_WORKSPACE_ID,
        "workspace_role": "viewer",
    }

    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE workspace_memberships SET status = ?
               WHERE id = 'membership:collaborator'""",
            (membership_status,),
        )

    denied = client.get("/test/membership-context")
    assert denied.status_code == 403

    # Membership revocation is checked independently of session validity:
    # the old cookie remains bound to an active principal but grants no access.
    assert app.state.auth_store.resolve_session_principal(token) == (
        "principal:collaborator"
    )
