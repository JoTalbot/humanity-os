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


def test_single_session_revocation_rolls_back_when_audit_append_fails(tmp_path):
    database = tmp_path / "session-revocation-rollback.sqlite3"
    app = create_app(str(database))
    auth = app.state.auth_store
    token, _ = auth.create_session()

    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TRIGGER reject_session_revocation_audit
               BEFORE INSERT ON auth_audit_events
               WHEN NEW.event_type = 'session_revoked'
               BEGIN SELECT RAISE(ABORT, 'forced audit failure'); END"""
        )

    with pytest.raises(sqlite3.IntegrityError, match="forced audit failure"):
        auth.revoke_session(
            token,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )

    assert auth.validate_session(token)
    assert not any(
        event["event_type"] == "session_revoked"
        for event in auth.list_audit_events(workspace_id=OWNER_WORKSPACE_ID)
    )


def test_non_owner_logout_records_session_revocation_in_selected_workspace(tmp_path):
    database = tmp_path / "non-owner-logout-scope.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:logout-user"
    workspace_id = "workspace:logout"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'logout', 'Logout workspace', 'personal', 'private', ?, ?)""",
            (workspace_id, OWNER_PRINCIPAL_ID, "2026-12-23T00:00:00+00:00"),
        )
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Logout user', 'active', ?)""",
            (principal_id, "2026-12-23T00:00:00+00:00"),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:logout-user', ?, ?, 'editor', 'active', ?)""",
            (workspace_id, principal_id, "2026-12-23T00:00:00+00:00"),
        )

    auth = app.state.auth_store
    token, csrf = auth.create_session(principal_id)
    client = TestClient(app, client=("127.0.0.1", 50001))
    client.cookies.set("humanity_session", token)

    response = client.post(
        "/auth/logout",
        headers={
            "X-CSRF-Token": csrf,
            "X-Humanity-Workspace": workspace_id,
        },
    )

    assert response.status_code == 204
    assert not auth.validate_session(token)
    events = auth.list_audit_events(workspace_id=workspace_id)
    assert any(
        event["event_type"] == "session_revoked"
        and event["actor_kind"] == "human"
        and event["actor_id"] == principal_id
        for event in events
    )


def test_session_creation_rolls_back_when_audit_append_fails(tmp_path):
    database = tmp_path / "session-creation-rollback.sqlite3"
    app = create_app(str(database))
    auth = app.state.auth_store

    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TRIGGER reject_session_creation_audit
               BEFORE INSERT ON auth_audit_events
               WHEN NEW.event_type = 'session_created'
               BEGIN SELECT RAISE(ABORT, 'forced audit failure'); END"""
        )

    with pytest.raises(sqlite3.IntegrityError, match="forced audit failure"):
        auth.create_session()

    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM auth_sessions").fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM auth_audit_events WHERE event_type = 'session_created'"
        ).fetchone()[0] == 0


def test_owner_password_change_rolls_back_when_audit_append_fails(tmp_path):
    database = tmp_path / "password-change-rollback.sqlite3"
    app = create_app(str(database))
    auth = app.state.auth_store
    old_password = "correct horse battery staple"
    new_password = "new correct horse battery staple"
    auth.set_owner_password(old_password)
    token, _ = auth.create_session()

    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TRIGGER reject_password_change_audit
               BEFORE INSERT ON auth_audit_events
               WHEN NEW.event_type = 'owner_password_changed'
               BEGIN SELECT RAISE(ABORT, 'forced audit failure'); END"""
        )

    with pytest.raises(sqlite3.IntegrityError, match="forced audit failure"):
        auth.change_owner_password(old_password, new_password)

    assert auth.verify_owner_password(old_password)
    assert not auth.verify_owner_password(new_password)
    assert auth.validate_session(token)
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM auth_audit_events WHERE event_type = 'owner_password_changed'"
        ).fetchone()[0] == 1
