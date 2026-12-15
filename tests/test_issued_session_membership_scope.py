import sqlite3

from fastapi import Request
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID


def test_issued_session_rechecks_membership_status_and_workspace_selection(tmp_path):
    database = tmp_path / "issued-session-membership-recheck.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:session-membership-recheck"
    workspace_id = "workspace:session-membership-recheck"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Session Member', 'active', '2026-12-14T00:00:00+00:00')""",
            (principal_id,),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'session-check', 'Session Check', 'personal', 'private', ?,
                         '2026-12-14T00:00:00+00:00')""",
            (workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:session-check', ?, ?, 'editor', 'active',
                         '2026-12-14T00:00:00+00:00')""",
            (workspace_id, principal_id),
        )

    async def workspace_context(request: Request):
        return {
            "principal_id": request.state.principal_id,
            "workspace_id": request.state.workspace_id,
        }

    app.add_api_route("/test/session-workspace", workspace_context, methods=["GET"])
    client = TestClient(app, client=("127.0.0.1", 50000))
    token, _ = app.state.auth_store.create_session(principal_id)
    client.cookies.set("humanity_session", token)

    # The already-issued session is valid while its membership is active.
    first = client.get("/test/session-workspace")
    assert first.status_code == 200
    assert first.json() == {
        "principal_id": principal_id,
        "workspace_id": workspace_id,
    }

    # Suspending membership takes effect immediately, without waiting for
    # session expiry or requiring the session token to be rotated.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE workspace_memberships SET status = 'suspended' WHERE id = ?",
            ("membership:session-check",),
        )
    suspended = client.get("/test/session-workspace")
    assert suspended.status_code == 403

    # Re-activation plus a second active membership forces explicit selection.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE workspace_memberships SET status = 'active' WHERE id = ?",
            ("membership:session-check",),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES ('workspace:session-check-second', 'session-check-second',
                         'Second Session Check', 'personal', 'private', ?,
                         '2026-12-14T00:00:00+00:00')""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:session-check-second',
                         'workspace:session-check-second', ?, 'viewer', 'active',
                         '2026-12-14T00:00:00+00:00')""",
            (principal_id,),
        )

    selection_required = client.get("/test/session-workspace")
    assert selection_required.status_code == 400
    selected = client.get(
        "/test/session-workspace",
        headers={"X-Humanity-Workspace": "workspace:session-check-second"},
    )
    assert selected.status_code == 200
    assert selected.json()["workspace_id"] == "workspace:session-check-second"

    # Revoking the selected membership also invalidates that context immediately.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE workspace_memberships SET status = 'revoked' WHERE id = ?",
            ("membership:session-check-second",),
        )
    revoked = client.get(
        "/test/session-workspace",
        headers={"X-Humanity-Workspace": "workspace:session-check-second"},
    )
    assert revoked.status_code == 403



def test_issued_session_is_denied_immediately_when_principal_is_suspended(tmp_path):
    database = tmp_path / "issued-session-principal-status.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:session-principal-status"
    workspace_id = "workspace:session-principal-status"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Suspended Session Member', 'active',
                       '2026-12-15T00:00:00+00:00')""",
            (principal_id,),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'session-principal-status', 'Session Principal Status',
                         'personal', 'private', ?, '2026-12-15T00:00:00+00:00')""",
            (workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:session-principal-status', ?, ?, 'editor',
                         'active', '2026-12-15T00:00:00+00:00')""",
            (workspace_id, principal_id),
        )

    async def workspace_context(request: Request):
        return {"principal_id": request.state.principal_id}

    app.add_api_route("/test/session-principal-status", workspace_context, methods=["GET"])
    client = TestClient(app, client=("127.0.0.1", 50000))
    token, _ = app.state.auth_store.create_session(principal_id)
    client.cookies.set("humanity_session", token)

    assert client.get("/test/session-principal-status").status_code == 200

    # Principal suspension must invalidate an already-issued session immediately,
    # even while the workspace membership itself remains active.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE principals SET status = 'suspended' WHERE id = ?",
            (principal_id,),
        )
    suspended = client.get("/test/session-principal-status")
    # A suspended principal no longer authenticates; invalid sessions use 401.
    assert suspended.status_code == 401

    # Reactivation restores access through the same unexpired session, proving
    # that the denial comes from live principal status rather than token expiry.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE principals SET status = 'active' WHERE id = ?",
            (principal_id,),
        )
    reactivated = client.get("/test/session-principal-status")
    assert reactivated.status_code == 200


def test_issued_session_is_denied_immediately_after_membership_deletion(tmp_path):
    database = tmp_path / "issued-session-membership-deletion.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:session-membership-deletion"
    workspace_id = "workspace:session-membership-deletion"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Deleted Membership Session', 'active',
                       '2026-12-15T00:00:00+00:00')""",
            (principal_id,),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'session-membership-deletion', 'Membership Deletion',
                         'personal', 'private', ?, '2026-12-15T00:00:00+00:00')""",
            (workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:session-membership-deletion', ?, ?, 'editor',
                         'active', '2026-12-15T00:00:00+00:00')""",
            (workspace_id, principal_id),
        )

    async def workspace_context(request: Request):
        return {
            "principal_id": request.state.principal_id,
            "workspace_id": request.state.workspace_id,
        }

    app.add_api_route(
        "/test/session-membership-deletion", workspace_context, methods=["GET"]
    )
    client = TestClient(app, client=("127.0.0.1", 50000))
    token, _ = app.state.auth_store.create_session(principal_id)
    client.cookies.set("humanity_session", token)

    allowed = client.get("/test/session-membership-deletion")
    assert allowed.status_code == 200
    assert allowed.json() == {
        "principal_id": principal_id,
        "workspace_id": workspace_id,
    }

    # Removing the membership must revoke workspace access for the existing
    # unexpired session; no token rotation or session expiry is required.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "DELETE FROM workspace_memberships WHERE id = ?",
            ("membership:session-membership-deletion",),
        )

    denied = client.get("/test/session-membership-deletion")
    assert denied.status_code == 403
