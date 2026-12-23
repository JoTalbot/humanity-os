import sqlite3

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_non_owner_session_revocation_uses_selected_workspace_and_is_audited_atomically(tmp_path):
    database = tmp_path / "non-owner-session-revocation.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:second-workspace-user"
    workspace_id = "workspace:second"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'second', 'Second', 'personal', 'private', ?, ?)""",
            (workspace_id, OWNER_PRINCIPAL_ID, "2026-12-23T00:00:00+00:00"),
        )
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Second workspace user', 'active', ?)""",
            (principal_id, "2026-12-23T00:00:00+00:00"),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', ?)""",
            (
                "membership:second-workspace-user",
                workspace_id,
                principal_id,
                "2026-12-23T00:00:00+00:00",
            ),
        )

    auth = app.state.auth_store
    current_token, csrf = auth.create_session(principal_id)
    other_token, _ = auth.create_session(principal_id)
    client = TestClient(app, client=("127.0.0.1", 50000))
    client.cookies.set("humanity_session", current_token)

    response = client.delete(
        "/auth/sessions/others",
        headers={
            "X-CSRF-Token": csrf,
            "X-Humanity-Workspace": workspace_id,
        },
    )

    assert response.status_code == 200
    assert response.json() == {"revoked": 1}
    assert auth.validate_session(current_token)
    assert not auth.validate_session(other_token)
    events = auth.list_audit_events(workspace_id=workspace_id)
    revocation = next(event for event in events if event["event_type"] == "other_sessions_revoked")
    assert revocation["actor_kind"] == "human"
    assert revocation["actor_id"] == principal_id

    remaining_token, _ = auth.create_session(principal_id)
    with pytest.raises(PermissionError, match="Active principal membership"):
        auth.revoke_other_sessions(
            current_token,
            principal_id=principal_id,
            workspace_id=OWNER_WORKSPACE_ID,
        )
    assert auth.validate_session(remaining_token)
