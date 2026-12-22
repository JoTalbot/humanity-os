import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_WORKSPACE_ID


def test_existing_admin_session_rechecks_membership_status_changes(tmp_path):
    database = tmp_path / "issued-session-membership-status.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:issued-session-membership-status"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Status-change admin', 'active',
                       '2026-12-15T00:00:00+00:00')""",
            (principal_id,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'admin', 'active', '2026-12-15T00:00:00+00:00')""",
            (f"membership:{principal_id}", OWNER_WORKSPACE_ID, principal_id),
        )

    client = TestClient(app, client=("127.0.0.1", 50000))
    token, _ = app.state.auth_store.create_session(principal_id)
    client.cookies.set("humanity_session", token)

    # The issued session initially has the active Admin capability.
    assert client.get("/auth/events").status_code == 200

    # Suspending membership must revoke the capability without rotating the
    # browser session or changing the principal's own active status.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE workspace_memberships SET status = 'suspended'
               WHERE principal_id = ? AND workspace_id = ?""",
            (principal_id, OWNER_WORKSPACE_ID),
        )
    assert client.get("/auth/events").status_code == 403

    # Reactivation restores the membership-derived capability for that session.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE workspace_memberships SET status = 'active'
               WHERE principal_id = ? AND workspace_id = ?""",
            (principal_id, OWNER_WORKSPACE_ID),
        )
    assert client.get("/auth/events").status_code == 200

    # Revocation is also immediate and cannot be bypassed by the still-issued
    # session cookie.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE workspace_memberships SET status = 'revoked'
               WHERE principal_id = ? AND workspace_id = ?""",
            (principal_id, OWNER_WORKSPACE_ID),
        )
    assert client.get("/auth/events").status_code == 403
