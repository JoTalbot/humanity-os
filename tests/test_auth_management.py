from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.auth import AuthStore

CURRENT_PASSWORD = "correct horse battery staple"
NEW_PASSWORD = "another secure password"


def _signed_in(tmp_path):
    database = tmp_path / "auth-management.sqlite3"
    AuthStore(database).set_owner_password(CURRENT_PASSWORD)
    app = create_app(str(database))
    client = TestClient(app, client=("127.0.0.1", 50000))
    login = client.post("/auth/login", json={"password": CURRENT_PASSWORD})
    assert login.status_code == 200
    return app, client, login.json()["csrf_token"]


def test_session_inventory_exposes_metadata_only_and_revokes_other_sessions(tmp_path):
    app, client, csrf = _signed_in(tmp_path)
    other_token, _ = app.state.auth_store.create_session()

    response = client.get("/auth/sessions")
    assert response.status_code == 200
    sessions = response.json()["items"]
    assert len(sessions) == 2
    assert sum(item["is_current"] for item in sessions) == 1
    assert all(set(item) == {"created_at", "expires_at", "is_current"} for item in sessions)
    assert other_token not in response.text
    assert "token_hash" not in response.text
    assert "csrf_hash" not in response.text

    denied = client.delete("/auth/sessions/others")
    assert denied.status_code == 403

    revoked = client.delete(
        "/auth/sessions/others", headers={"X-CSRF-Token": csrf}
    )
    assert revoked.status_code == 200
    assert revoked.json() == {"revoked": 1}
    assert app.state.auth_store.validate_session(other_token) is False
    current_token = client.cookies.get("humanity_session")
    assert app.state.auth_store.validate_session(current_token) is True
    assert len(client.get("/auth/sessions").json()["items"]) == 1
    assert any(
        event["event_type"] == "other_sessions_revoked"
        for event in app.state.auth_store.list_audit_events()
    )


def test_password_change_requires_csrf_and_current_password_then_revokes_all_sessions(tmp_path):
    app, client, csrf = _signed_in(tmp_path)
    current_token = client.cookies.get("humanity_session")
    payload = {"current_password": CURRENT_PASSWORD, "new_password": NEW_PASSWORD}

    missing_csrf = client.post("/auth/password", json=payload)
    assert missing_csrf.status_code == 403
    assert app.state.auth_store.validate_session(current_token) is True

    changed = client.post(
        "/auth/password", json=payload, headers={"X-CSRF-Token": csrf}
    )
    assert changed.status_code == 200
    assert changed.json() == {"changed": True}
    assert app.state.auth_store.validate_session(current_token) is False
    assert client.post("/auth/login", json={"password": CURRENT_PASSWORD}).status_code == 401

    new_login = client.post("/auth/login", json={"password": NEW_PASSWORD})
    assert new_login.status_code == 200
    assert client.get("/auth/sessions").status_code == 200
    assert any(
        event["event_type"] == "owner_password_changed"
        for event in app.state.auth_store.list_audit_events()
    )


def test_password_change_rejects_wrong_current_password_without_revoking_session(tmp_path):
    app, client, csrf = _signed_in(tmp_path)
    current_token = client.cookies.get("humanity_session")
    response = client.post(
        "/auth/password",
        json={"current_password": "incorrect current password", "new_password": NEW_PASSWORD},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 403
    assert app.state.auth_store.validate_session(current_token) is True
    assert app.state.auth_store.verify_owner_password(CURRENT_PASSWORD) is True


def test_bearer_authentication_cannot_manage_browser_sessions(tmp_path):
    database = tmp_path / "bearer-auth.sqlite3"
    AuthStore(database).set_owner_password(CURRENT_PASSWORD)
    token = "b" * 40
    app = create_app(str(database), api_token=token)
    client = TestClient(app, client=("127.0.0.1", 50000))
    headers = {"Authorization": "Bearer " + token}
    assert client.get("/auth/sessions", headers=headers).status_code == 403
    assert client.delete("/auth/sessions/others", headers=headers).status_code == 403
    assert client.post(
        "/auth/password",
        json={"current_password": CURRENT_PASSWORD, "new_password": NEW_PASSWORD},
        headers=headers,
    ).status_code == 403


def test_audit_event_reads_with_explicit_none_are_owner_workspace_scoped(tmp_path):
    import sqlite3

    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    database = tmp_path / "audit-workspace-scope.sqlite3"
    auth = AuthStore(database)
    # The domain ownership migration waits until every domain store exists.
    # Initialize the full application before asserting the migrated audit schema.
    create_app(str(database))
    now = "2026-12-07T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:private', 'private', 'Private', 'shared',
                   'workspace', ?, ?
               )""",
            (OWNER_PRINCIPAL_ID, now),
        )
        connection.execute(
            """INSERT INTO auth_audit_events(
                   occurred_at, event_type, subject, workspace_id
               ) VALUES (?, 'private_workspace_event', 'private', 'workspace:private')""",
            (now,),
        )
        connection.execute(
            """INSERT INTO auth_audit_events(
                   occurred_at, event_type, subject, workspace_id
               ) VALUES (?, 'owner_workspace_event', 'owner', ?)""",
            (now, OWNER_WORKSPACE_ID),
        )

    events = auth.list_audit_events(workspace_id=None)
    assert [event["event_type"] for event in events] == ["owner_workspace_event"]

def test_audit_event_reads_fail_closed_when_workspace_scope_column_is_missing(tmp_path):
    import sqlite3

    import pytest

    database = tmp_path / "damaged-audit-scope.sqlite3"
    auth = AuthStore(database)
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO auth_audit_events(occurred_at, event_type, subject, workspace_id)
               VALUES ('2026-12-25T00:00:00+00:00', 'owner_event', 'owner',
                       'workspace:local-owner')"""
        )
        connection.execute(
            """INSERT INTO auth_audit_events(occurred_at, event_type, subject, workspace_id)
               VALUES ('2026-12-25T00:00:01+00:00', 'foreign_event', 'foreign',
                       'workspace:foreign')"""
        )
        connection.execute("ALTER TABLE auth_audit_events DROP COLUMN workspace_id")

    with pytest.raises(PermissionError, match="workspace scope is unavailable"):
        auth.list_audit_events(workspace_id=None)


def test_audit_event_writes_explicit_owner_workspace_scope(tmp_path):
    import sqlite3

    from humanity_os.schema import OWNER_WORKSPACE_ID

    database = tmp_path / "audit-write-owner-scope.sqlite3"
    auth = AuthStore(database)
    auth.record_audit_event("explicit_owner_scope", "owner")

    with sqlite3.connect(database) as connection:
        row = connection.execute(
            "SELECT workspace_id FROM auth_audit_events WHERE event_type = ?",
            ("explicit_owner_scope",),
        ).fetchone()
    assert row == (OWNER_WORKSPACE_ID,)


def test_audit_event_writes_fail_closed_when_workspace_scope_column_is_missing(tmp_path):
    import sqlite3

    import pytest

    database = tmp_path / "damaged-audit-write-scope.sqlite3"
    auth = AuthStore(database)
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO auth_audit_events(occurred_at, event_type, subject, workspace_id)
               VALUES ('2026-12-25T00:00:00+00:00', 'owner_event', 'owner',
                       'workspace:local-owner')"""
        )
        connection.execute(
            """INSERT INTO auth_audit_events(occurred_at, event_type, subject, workspace_id)
               VALUES ('2026-12-25T00:00:01+00:00', 'foreign_event', 'foreign',
                       'workspace:foreign')"""
        )
        connection.execute("ALTER TABLE auth_audit_events DROP COLUMN workspace_id")
        before = connection.execute(
            "SELECT id, occurred_at, event_type, subject FROM auth_audit_events ORDER BY id"
        ).fetchall()

    with pytest.raises(PermissionError, match="workspace scope is unavailable"):
        auth.record_audit_event("must_not_be_written", "owner")

    with sqlite3.connect(database) as connection:
        after = connection.execute(
            "SELECT id, occurred_at, event_type, subject FROM auth_audit_events ORDER BY id"
        ).fetchall()
    assert after == before
