import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_session_inventory_and_revocation_are_scoped_to_authenticated_principal(
    tmp_path,
):
    database = tmp_path / "auth-session-principal-scope.sqlite3"
    app = create_app(str(database))
    admin_id = "principal:session-scope-admin"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Session scope admin', 'active',
                       '2026-12-18T00:00:00+00:00')""",
            (admin_id,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'admin', 'active', '2026-12-18T00:00:00+00:00')""",
            (f"membership:{admin_id}", OWNER_WORKSPACE_ID, admin_id),
        )

    auth = app.state.auth_store
    admin_current, csrf = auth.create_session(admin_id)
    admin_other, _ = auth.create_session(admin_id)
    owner_session, _ = auth.create_session(OWNER_PRINCIPAL_ID)

    client = TestClient(app, client=("127.0.0.1", 50000))
    client.cookies.set("humanity_session", admin_current)

    inventory = client.get("/auth/sessions")
    assert inventory.status_code == 200
    assert len(inventory.json()["items"]) == 2
    assert sum(item["is_current"] for item in inventory.json()["items"]) == 1
    assert admin_other not in inventory.text
    assert owner_session not in inventory.text

    revoked = client.delete(
        "/auth/sessions/others", headers={"X-CSRF-Token": csrf}
    )
    assert revoked.status_code == 200
    assert revoked.json() == {"revoked": 1}
    assert auth.validate_session(admin_current) is True
    assert auth.validate_session(admin_other) is False
    assert auth.validate_session(owner_session) is True

    remaining = client.get("/auth/sessions")
    assert remaining.status_code == 200
    assert len(remaining.json()["items"]) == 1
    assert remaining.json()["items"][0]["is_current"] is True

    with sqlite3.connect(database) as connection:
        audit = connection.execute(
            """SELECT authorship.actor_kind, authorship.actor_id,
                      authorship.visibility
               FROM auth_audit_events AS event
               JOIN resource_authorship AS authorship
                 ON authorship.resource_type = 'auth_audit_events'
                AND authorship.resource_id = CAST(event.id AS TEXT)
                AND authorship.workspace_id = event.workspace_id
               WHERE event.event_type = 'other_sessions_revoked'
               ORDER BY event.id DESC LIMIT 1"""
        ).fetchone()

    assert audit == ("human", admin_id, "personal_private")
