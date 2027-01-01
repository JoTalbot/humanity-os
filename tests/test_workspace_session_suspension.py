"""An existing session must observe workspace membership suspension immediately."""

import sqlite3

from fastapi import Request
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_WORKSPACE_ID


def test_existing_session_rejects_suspended_membership_on_next_request(tmp_path):
    database = tmp_path / "workspace-session-membership-suspension.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:session-membership-suspension"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (?, 'human', 'Membership suspension', 'active',
                         '2027-01-01T00:00:00+00:00')""",
            (principal_id,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active',
                         '2027-01-01T00:00:00+00:00')""",
            (f"membership:{principal_id}", OWNER_WORKSPACE_ID, principal_id),
        )

    handler_calls = []

    async def workspace_role(request: Request):
        handler_calls.append(request.state.principal_id)
        return {"role": request.state.workspace_role}

    app.add_api_route(
        "/test/workspace-membership-suspension", workspace_role, methods=["GET"]
    )
    client = TestClient(app, client=("127.0.0.1", 50000))
    token, _csrf = app.state.auth_store.create_session(principal_id)
    client.cookies.set("humanity_session", token)

    before = client.get("/test/workspace-membership-suspension")
    assert before.status_code == 200, before.text
    assert before.json() == {"role": "editor"}
    assert handler_calls == [principal_id]

    # Keep the principal, cookie and session active. Only suspend the
    # membership; the very next request must fail before handler execution.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE workspace_memberships
               SET status = 'suspended'
               WHERE workspace_id = ? AND principal_id = ?""",
            (OWNER_WORKSPACE_ID, principal_id),
        )

    after = client.get("/test/workspace-membership-suspension")
    assert after.status_code == 403
    assert handler_calls == [principal_id]
