import sqlite3

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_auth_events_api_filters_personal_private_events_by_authenticated_admin(
    tmp_path,
):
    database = tmp_path / "auth-events-api-visibility.sqlite3"
    app = create_app(str(database))
    admin_id = "principal:audit-admin"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', ?, 'active', '2026-12-18T00:00:00+00:00')""",
            (admin_id, admin_id),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'admin', 'active', '2026-12-18T00:00:00+00:00')""",
            (f"membership:{admin_id}", OWNER_WORKSPACE_ID, admin_id),
        )

    audit = app.state.auth_store
    audit.record_audit_event(
        "owner_private_event",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
        actor_kind="human",
    )
    audit.record_audit_event(
        "admin_private_event",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=admin_id,
        actor_kind="human"
    )
    audit.record_audit_event(
        "system_event", workspace_id=OWNER_WORKSPACE_ID, actor_id=None, actor_kind="system"
    )

    token, _ = audit.create_session(admin_id)
    client = TestClient(app, client=("127.0.0.1", 50000))
    client.cookies.set("humanity_session", token)

    response = client.get("/auth/events")

    assert response.status_code == 200
    assert {item["event_type"] for item in response.json()["items"]} == {
        "admin_private_event",
        "session_created",
        "system_event",
    }
    assert "owner_private_event" not in response.text
    assert OWNER_PRINCIPAL_ID != admin_id



def test_audit_event_store_requires_explicit_write_identity(tmp_path):
    app = create_app(str(tmp_path / "audit-write-explicit-scope.sqlite3"))
    audit = app.state.auth_store

    with pytest.raises(TypeError):
        audit.record_audit_event("missing_workspace", actor_id=OWNER_PRINCIPAL_ID, actor_kind="human")
    with pytest.raises(TypeError):
        audit.record_audit_event("missing_actor", workspace_id=OWNER_WORKSPACE_ID, actor_kind="human")
    with pytest.raises(TypeError):
        audit.record_audit_event("missing_actor_kind", workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="explicit workspace"):
        audit.record_audit_event("null_workspace", workspace_id=None, actor_id=OWNER_PRINCIPAL_ID, actor_kind="human")


def test_audit_event_store_requires_explicit_workspace_and_principal(tmp_path):
    app = create_app(str(tmp_path / "audit-explicit-scope.sqlite3"))
    audit = app.state.auth_store

    with pytest.raises(TypeError):
        audit.list_audit_events(principal_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(TypeError):
        audit.list_audit_events(workspace_id=OWNER_WORKSPACE_ID)
    with pytest.raises(ValueError, match="explicit workspace"):
        audit.list_audit_events(
            workspace_id=None, principal_id=OWNER_PRINCIPAL_ID
        )
    with pytest.raises(ValueError, match="explicit principal"):
        audit.list_audit_events(
            workspace_id=OWNER_WORKSPACE_ID, principal_id=None
        )
    with pytest.raises(ValueError, match="explicit principal"):
        audit.list_audit_events(
            workspace_id=OWNER_WORKSPACE_ID, principal_id=""
        )
