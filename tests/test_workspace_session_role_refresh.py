"""Existing browser sessions must observe membership role changes immediately."""

import sqlite3

from fastapi import Request
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_WORKSPACE_ID


def test_existing_session_resolves_updated_membership_role_on_next_request(tmp_path):
    database = tmp_path / "workspace-session-role-refresh.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:session-role-refresh"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (?, 'human', 'Role refresh', 'active',
                         '2027-01-01T00:00:00+00:00')""",
            (principal_id,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active',
                         '2027-01-01T00:00:00+00:00')""",
            (
                f"membership:{principal_id}",
                OWNER_WORKSPACE_ID,
                principal_id,
            ),
        )

    async def workspace_role(request: Request):
        return {
            "principal_id": request.state.principal_id,
            "workspace_id": request.state.workspace_id,
            "role": request.state.workspace_role,
        }

    app.add_api_route("/test/workspace-role-refresh", workspace_role, methods=["GET"])
    client = TestClient(app, client=("127.0.0.1", 50000))
    token, _csrf = app.state.auth_store.create_session(principal_id)
    client.cookies.set("humanity_session", token)

    before = client.get("/test/workspace-role-refresh")
    assert before.status_code == 200, before.text
    assert before.json() == {
        "principal_id": principal_id,
        "workspace_id": OWNER_WORKSPACE_ID,
        "role": "editor",
    }

    # Keep the same principal, session token and active membership. Only the
    # membership role changes, so the next request must not reuse stale role
    # data captured when the cookie-backed session was issued.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE workspace_memberships
               SET role = 'viewer'
               WHERE workspace_id = ? AND principal_id = ?""",
            (OWNER_WORKSPACE_ID, principal_id),
        )

    after = client.get("/test/workspace-role-refresh")
    assert after.status_code == 200, after.text
    assert after.json() == {
        "principal_id": principal_id,
        "workspace_id": OWNER_WORKSPACE_ID,
        "role": "viewer",
    }
