import sqlite3

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_WORKSPACE_ID


def _add_principal(connection, principal_id, name, workspace_id, role="editor"):
    connection.execute(
        """INSERT INTO principals(id, kind, display_name, status, created_at)
           VALUES (?, 'human', ?, 'active', '2026-12-18T00:00:00+00:00')""",
        (principal_id, name),
    )
    connection.execute(
        """INSERT INTO workspace_memberships(
               id, workspace_id, principal_id, role, status, created_at
           ) VALUES (?, ?, ?, ?, 'active', '2026-12-18T00:00:00+00:00')""",
        (f"membership:{principal_id}:{workspace_id}", workspace_id, principal_id, role),
    )


def test_workspace_admin_can_suspend_and_reactivate_member_without_reviving_sessions(tmp_path):
    database = tmp_path / "principal-lifecycle-admin-api.sqlite3"
    app = create_app(str(database))
    admin_id = "principal:lifecycle-admin"
    member_id = "principal:lifecycle-member"

    with sqlite3.connect(database) as connection:
        _add_principal(connection, admin_id, "Lifecycle admin", OWNER_WORKSPACE_ID, "admin")
        _add_principal(connection, member_id, "Lifecycle member", OWNER_WORKSPACE_ID)

    auth = app.state.auth_store
    admin_token, admin_csrf = auth.create_session(admin_id)
    member_token, _ = auth.create_session(member_id)
    client = TestClient(app, client=("127.0.0.1", 51000))
    client.cookies.set("humanity_session", admin_token)

    listing = client.get("/auth/principals")
    assert listing.status_code == 200
    assert listing.json()["can_manage"] is True
    assert any(item["id"] == member_id for item in listing.json()["items"])

    suspended = client.post(
        "/auth/principals/lifecycle",
        headers={"X-CSRF-Token": admin_csrf},
        json={"principal_id": member_id, "status": "suspended"},
    )
    assert suspended.status_code == 200
    assert suspended.json()["previous_status"] == "active"
    assert auth.resolve_session_principal(member_token) is None

    reactivated = client.post(
        "/auth/principals/lifecycle",
        headers={"X-CSRF-Token": admin_csrf},
        json={"principal_id": member_id, "status": "active"},
    )
    assert reactivated.status_code == 200
    assert reactivated.json()["status"] == "active"
    assert auth.resolve_session_principal(member_token) is None

    events = client.get("/auth/events").json()["items"]
    lifecycle_events = [event["event_type"] for event in events if event["subject"] == member_id]
    assert "principal_lifecycle_suspended" in lifecycle_events
    assert "principal_lifecycle_active" in lifecycle_events


def test_principal_lifecycle_api_requires_members_manage_and_csrf(tmp_path):
    database = tmp_path / "principal-lifecycle-permissions.sqlite3"
    app = create_app(str(database))
    editor_id = "principal:lifecycle-editor"
    target_id = "principal:lifecycle-target"

    with sqlite3.connect(database) as connection:
        _add_principal(connection, editor_id, "Lifecycle editor", OWNER_WORKSPACE_ID, "editor")
        _add_principal(connection, target_id, "Lifecycle target", OWNER_WORKSPACE_ID)

    token, csrf = app.state.auth_store.create_session(editor_id)
    client = TestClient(app, client=("127.0.0.1", 51001))
    client.cookies.set("humanity_session", token)

    listing = client.get("/auth/principals")
    assert listing.status_code == 200
    assert listing.json()["can_manage"] is False
    assert any(item["id"] == target_id for item in listing.json()["items"])

    missing_csrf = client.post(
        "/auth/principals/lifecycle",
        json={"principal_id": target_id, "status": "inactive"},
    )
    assert missing_csrf.status_code == 403

    denied_write = client.post(
        "/auth/principals/lifecycle",
        headers={"X-CSRF-Token": csrf},
        json={"principal_id": target_id, "status": "inactive"},
    )
    assert denied_write.status_code == 403


def test_global_lifecycle_change_is_blocked_for_multi_workspace_identity(tmp_path):
    database = tmp_path / "principal-lifecycle-multi-workspace.sqlite3"
    app = create_app(str(database))
    admin_id = "principal:multi-workspace-admin"
    target_id = "principal:multi-workspace-target"
    other_workspace = "workspace:secondary"

    with sqlite3.connect(database) as connection:
        _add_principal(connection, admin_id, "Lifecycle admin", OWNER_WORKSPACE_ID, "admin")
        _add_principal(connection, target_id, "Shared identity", OWNER_WORKSPACE_ID)
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'secondary', 'Secondary', 'shared', 'workspace', ?, ?)""",
            (other_workspace, admin_id, "2026-12-18T00:00:00+00:00"),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'viewer', 'active', ?)""",
            ("membership:shared:secondary", other_workspace, target_id, "2026-12-18T00:00:00+00:00"),
        )

    with pytest.raises(PermissionError, match="another active workspace"):
        app.state.auth_store.set_principal_lifecycle(
            target_id, "inactive", workspace_id=OWNER_WORKSPACE_ID, actor_id=admin_id
        )
